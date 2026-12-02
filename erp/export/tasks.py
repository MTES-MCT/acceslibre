import hashlib
import os
import tempfile
from datetime import datetime, timezone

import boto3
from boto3.s3.transfer import TransferConfig
from celery import shared_task
from django.conf import settings
from django.http import QueryDict

from core.mailer import BrevoMailer
from erp.export.export import export_schema_to_csv
from erp.export.mappers import ExportMapper
from erp.utils import build_queryset, cleaned_search_params_as_dict


@shared_task()
def generate_csv_file(query_params, user_email, username):
    decoded_params = QueryDict(query_params)

    filters = cleaned_search_params_as_dict(decoded_params)
    queryset = (
        build_queryset(filters, decoded_params, with_zone=True)
        .select_related("user", "accessibilite", "activite")
        .prefetch_related("sources")
    )

    now = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    user_email_hash = hashlib.sha256(user_email.encode()).hexdigest()[:10]

    bucket_name = settings.S3_EXPORT_BUCKET_NAME
    file_name = f"export_{now}_{user_email_hash}.csv"

    s3 = boto3.client(
        "s3",
        endpoint_url=settings.S3_EXPORT_BUCKET_ENDPOINT_URL,
        # NOTE: following line required with boto3 1.36.x
        # config=Config(request_checksum_calculation="when_required", response_checksum_validation="when_required"),
    )

    # Stream the CSV to a temporary file instead of holding it (and its copies) in RAM:
    # for large exports, StringIO + getvalue() + put_object peaked at 2-3x the file size.
    tmp = tempfile.NamedTemporaryFile(suffix=".csv", delete=False)
    tmp_path = tmp.name
    tmp.close()
    try:
        export_schema_to_csv(tmp_path, erps=queryset, model=ExportMapper)
        with open(tmp_path, "rb") as csv_file:
            # upload_fileobj switches to a multipart upload above the threshold, which keeps
            # memory bounded (chunk size x concurrency). OVH Object Storage supports MPU.
            s3.upload_fileobj(
                csv_file,
                bucket_name,
                file_name,
                ExtraArgs={"ContentType": "text/csv"},
                Config=TransferConfig(max_concurrency=4),
            )
    finally:
        os.remove(tmp_path)

    file_url = s3.generate_presigned_url(
        "get_object", Params={"Bucket": bucket_name, "Key": file_name}, ExpiresIn=86400
    )
    BrevoMailer().send_email(
        to_list=user_email, template="export-results", context={"file_url": file_url, "username": username}
    )
