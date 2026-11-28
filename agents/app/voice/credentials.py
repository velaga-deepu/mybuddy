"""Per-conversation AWS credentials for the Bedrock bidirectional-stream SDK.

On AgentCore Runtime V2, anything captured at process start is frozen into the
deploy-time snapshot (AWS Sonic WebSocket sample README), so credentials are
resolved fresh for every conversation through the standard boto3 provider chain
(env vars / profile locally, the runtime's execution role when deployed).
"""

from __future__ import annotations

import boto3
from smithy_aws_core.identity.components import AWSCredentialsIdentity, AWSIdentityProperties
from smithy_core.aio.interfaces.identity import IdentityResolver
from smithy_core.exceptions import SmithyIdentityError


class Boto3CredentialsResolver(IdentityResolver[AWSCredentialsIdentity, AWSIdentityProperties]):
    def __init__(self, session: boto3.Session | None = None) -> None:
        self._session = session or boto3.Session()

    def __deepcopy__(self, memo: dict) -> "Boto3CredentialsResolver":
        # The SDK deep-copies its Config; a boto3 Session holds an SSLContext that
        # can't be copied. Sharing the resolver is safe: it only reads credentials.
        return self

    async def get_identity(self, *, properties: AWSIdentityProperties) -> AWSCredentialsIdentity:
        creds = self._session.get_credentials()
        if creds is None:
            raise SmithyIdentityError("No AWS credentials available")
        frozen = creds.get_frozen_credentials()  # refreshes if near expiry
        return AWSCredentialsIdentity(
            access_key_id=frozen.access_key,
            secret_access_key=frozen.secret_key,
            session_token=frozen.token,
        )
