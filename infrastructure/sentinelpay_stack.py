from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
)
from aws_cdk import (
    aws_apigateway as apigw,
)
from aws_cdk import (
    aws_dynamodb as dynamodb,
)
from aws_cdk import (
    aws_lambda as _lambda,
)
from aws_cdk import (
    aws_lambda_event_sources as lambda_events,
)
from aws_cdk import (
    aws_secretsmanager as secretsmanager,
)
from aws_cdk import aws_sns as sns
from aws_cdk import (
    aws_sqs as sqs,
)
from build_asset import build
from constructs import Construct


class SentinelPayStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        live = self.node.try_get_context("peyLive") == "true"
        retention = RemovalPolicy.RETAIN if live else RemovalPolicy.DESTROY
        table = dynamodb.Table(
            self,
            "SentinelPayTable",
            partition_key=dynamodb.Attribute(
                name="PK", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(name="SK", type=dynamodb.AttributeType.STRING),
            stream=dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=retention,
        )
        table.add_global_secondary_index(
            index_name="GSI1",
            partition_key=dynamodb.Attribute(
                name="GSI1PK", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(
                name="GSI1SK", type=dynamodb.AttributeType.STRING
            ),
        )

        dlq = sqs.Queue(self, "WooSyncDlq", retention_period=Duration.days(7))
        woo_queue = sqs.Queue(
            self,
            "WooSyncQueue",
            visibility_timeout=Duration.seconds(60),
            dead_letter_queue=sqs.DeadLetterQueue(max_receive_count=3, queue=dlq),
        )

        secret = secretsmanager.Secret(
            self,
            "MerchantBindingsSecret",
            secret_name="sentinelpay/" + ("live" if live else "dev") + "/merchants",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template='{"api_keys":{},"bindings":{},"merchants":{}}',
                generate_string_key="_bootstrap",
            ),
            removal_policy=retention,
        )

        common_env = {
            "TABLE_NAME": table.table_name,
            "SECRET_ARN": secret.secret_arn,
            "WOO_SYNC_QUEUE_URL": woo_queue.queue_url,
            "PEY_MOCK_MODE": "false" if live else "true",
        }

        asset = _lambda.Code.from_asset(build())

        def make_fn(fn_id: str, handler: str) -> _lambda.Function:
            fn = _lambda.Function(
                self,
                fn_id,
                runtime=_lambda.Runtime.PYTHON_3_12,
                handler=handler,
                code=asset,
                timeout=Duration.seconds(15),
                environment=common_env,
            )
            return fn

        payments_fn = make_fn("PaymentsHandler", "handlers.payments.lambda_handler")
        webhooks_fn = make_fn("WebhooksHandler", "handlers.webhooks.lambda_handler")
        redemptions_fn = make_fn(
            "RedemptionsHandler", "handlers.redemptions.lambda_handler"
        )
        outbox_fn = make_fn(
            "OutboxWorkerHandler", "handlers.outbox_worker.lambda_handler"
        )

        screen_fn = make_fn("Screen", "dashboard.screen.lambda_handler")
        staff_fn = make_fn("Staff", "dashboard.staff.lambda_handler")
        relay_fn = make_fn("StreamRelay", "handlers.outbox_worker.enqueue")
        for fn in (payments_fn, webhooks_fn, redemptions_fn, outbox_fn, staff_fn):
            table.grant_read_write_data(fn)
            secret.grant_read(fn)
        table.grant_read_data(screen_fn)
        secret.grant_read(screen_fn)
        relay_fn.add_event_source(
            lambda_events.DynamoEventSource(
                table,
                starting_position=_lambda.StartingPosition.TRIM_HORIZON,
                batch_size=10,
                bisect_batch_on_error=True,
            )
        )
        reviews = sns.Topic(self, "ReviewNotifications")
        reviews.grant_publish(relay_fn)
        relay_fn.add_environment("REVIEW_TOPIC_ARN", reviews.topic_arn)
        CfnOutput(self, "ReviewTopicArn", value=reviews.topic_arn)
        woo_queue.grant_send_messages(relay_fn)
        outbox_fn.add_event_source(
            lambda_events.SqsEventSource(
                woo_queue, batch_size=1, report_batch_item_failures=True
            )
        )

        api = apigw.RestApi(
            self,
            "SentinelPayApi",
            rest_api_name="sentinelpay-commerce-api",
            deploy_options=apigw.StageOptions(stage_name="v1"),
        )

        payments_res = api.root.add_resource("payments")
        payments_res.add_method("POST", apigw.LambdaIntegration(payments_fn))
        payments_res.add_resource("{id}").add_method(
            "GET", apigw.LambdaIntegration(payments_fn)
        )

        api.root.add_resource("events").add_resource("pey").add_resource(
            "{binding}"
        ).add_method("POST", apigw.LambdaIntegration(webhooks_fn))

        api.root.add_resource("fulfillment").add_resource("redeem").add_method(
            "POST", apigw.LambdaIntegration(redemptions_fn)
        )

        api.root.add_resource("pay").add_resource("{id}").add_method(
            "GET", apigw.LambdaIntegration(screen_fn)
        )
        staff = api.root.add_resource("staff")
        for method in ("GET", "POST"):
            staff.add_method(method, apigw.LambdaIntegration(staff_fn))

        CfnOutput(self, "ApiBaseUrl", value=api.url)
        CfnOutput(self, "MerchantSecretArn", value=secret.secret_arn)
