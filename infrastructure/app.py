#!/usr/bin/env python3
import os
import aws_cdk as cdk
from sentinelpay_stack import SentinelPayStack

app = cdk.App()
SentinelPayStack(
    app,
    "SentinelPayCommerceLiveStack" if app.node.try_get_context("peyLive") == "true" else "SentinelPayCommerceDevStack",
    env=cdk.Environment(
        account=os.getenv("CDK_DEFAULT_ACCOUNT"),
        region=os.getenv("CDK_DEFAULT_REGION", "us-east-1"),
    ),
)
app.synth()
