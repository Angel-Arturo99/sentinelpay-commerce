from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_apigateway as apigw,
    aws_dynamodb as dynamodb,
    aws_lambda as _lambda,
    aws_lambda_event_sources as lambda_events,
    aws_secretsmanager as secretsmanager,
    aws_sqs as sqs,
)
from constructs import Construct


class SentinelPayStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        table = dynamodb.Table(
            self,
            "SentinelPayTable",
            partition_key=dynamodb.Attribute(name="PK", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="SK", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )
        table.add_global_secondary_index(
            index_name="GSI1",
            partition_key=dynamodb.Attribute(name="GSI1PK", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="GSI1SK", type=dynamodb.AttributeType.STRING),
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
            secret_name="sentinelpay/dev/merchants",
            generate_secret_string=secretsmanager.SecretStringGenerator(
                secret_string_template='{"api_keys":{},"bindings":{},"woo_callbacks":{}}',
                generate_string_key="_bootstrap",
            ),
            removal_policy=RemovalPolicy.DESTROY,
        )

        common_env = {
            "TABLE_NAME": table.table_name,
            "SECRET_ARN": secret.secret_arn,
            "WOO_SYNC_QUEUE_URL": woo_queue.queue_url,
            "PEY_MOCK_MODE": "true",
        }

        def make_fn(fn_id: str, handler: str) -> _lambda.Function:
            fn = _lambda.Function(
                self,
                fn_id,
                runtime=_lambda.Runtime.PYTHON_3_12,
                handler=handler,
                code=_lambda.Code.from_asset("../core"),
                timeout=Duration.seconds(15),
                environment=common_env,
            )
            table.grant_read_write_data(fn)
            secret.grant_read(fn)
            return fn

        payments_fn = make_fn("PaymentsHandler", "handlers.payments.lambda_handler")
        webhooks_fn = make_fn("WebhooksHandler", "handlers.webhooks.lambda_handler")
        redemptions_fn = make_fn("RedemptionsHandler", "handlers.redemptions.lambda_handler")
        outbox_fn = make_fn("OutboxWorkerHandler", "handlers.outbox_worker.lambda_handler")

        woo_queue.grant_send_messages(webhooks_fn)
        outbox_fn.add_event_source(lambda_events.SqsEventSource(woo_queue, batch_size=5))

        api = apigw.RestApi(
            self,
            "SentinelPayApi",
            rest_api_name="sentinelpay-commerce-api",
            deploy_options=apigw.StageOptions(stage_name="v1"),
        )

        payments_res = api.root.add_resource("payments")
        payments_res.add_method("POST", apigw.LambdaIntegration(payments_fn))
        payments_res.add_resource("{id}").add_method("GET", apigw.LambdaIntegration(payments_fn))

        api.root.add_resource("events").add_resource("pey").add_resource("{binding}").add_method(
            "POST", apigw.LambdaIntegration(webhooks_fn)
        )

        api.root.add_resource("orders").add_resource("{id}").add_resource("redemptions").add_method(
            "POST", apigw.LambdaIntegration(redemptions_fn)
        )

        CfnOutput(self, "ApiBaseUrl", value=api.url)
        CfnOutput(self, "MerchantSecretArn", value=secret.secret_arn)
