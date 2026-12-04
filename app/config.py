import os
from dotenv import load_dotenv

load_dotenv()


def normalize_database_url(url: str | None) -> str | None:
    """Normalize postgresql URL to explicitly use psycopg2 dialect driver."""
    if not url:
        return url
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg2://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg2://", 1)
    return url


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-key-change-in-prod")
    SQLALCHEMY_DATABASE_URI = normalize_database_url(os.getenv("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

    # Upload Validation & Request Size Policy
    MAX_UPLOAD_FILE_SIZE = int(os.getenv("MAX_UPLOAD_FILE_SIZE", str(10 * 1024 * 1024)))
    MULTIPART_OVERHEAD_BYTES = int(os.getenv("MULTIPART_OVERHEAD_BYTES", str(1024 * 1024)))
    MAX_CONTENT_LENGTH = int(
        os.getenv("MAX_CONTENT_LENGTH", str(MAX_UPLOAD_FILE_SIZE + MULTIPART_OVERHEAD_BYTES))
    )
    UPLOAD_SIGNATURE_CHUNK_BYTES = int(os.getenv("UPLOAD_SIGNATURE_CHUNK_BYTES", "8192"))
    MAX_OOXML_ZIP_ENTRIES = int(os.getenv("MAX_OOXML_ZIP_ENTRIES", "1000"))
    ALLOWED_UPLOAD_EXTENSIONS = frozenset({
        ".pdf",
        ".doc",
        ".docx",
        ".ppt",
        ".pptx",
        ".xls",
        ".xlsx",
        ".txt",
    })
    ALLOWED_UPLOAD_MIME_TYPES = {
        ".pdf": frozenset({"application/pdf", "application/x-pdf"}),
        ".doc": frozenset({"application/msword"}),
        ".docx": frozenset({
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/zip",
            "application/octet-stream",
        }),
        ".ppt": frozenset({"application/vnd.ms-powerpoint"}),
        ".pptx": frozenset({
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "application/zip",
            "application/octet-stream",
        }),
        ".xls": frozenset({"application/vnd.ms-excel"}),
        ".xlsx": frozenset({
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/zip",
            "application/octet-stream",
        }),
        ".txt": frozenset({"text/plain"}),
    }
    OLE2_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    ZIP_SIGNATURE = b"PK\x03\x04"
    OOXML_REQUIRED_PREFIXES = {
        ".docx": "word/",
        ".pptx": "ppt/",
        ".xlsx": "xl/",
    }

    # AWS / S3 Configuration
    S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "cloudops-sentinel-resources")
    AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
    AWS_ENDPOINT_URL = os.getenv("AWS_ENDPOINT_URL", None)
    AWS_PUBLIC_ENDPOINT_URL = os.getenv(
    "AWS_PUBLIC_ENDPOINT_URL",
    AWS_ENDPOINT_URL
    )

    # Simplified Admin Auth Configuration
    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")
    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@sentinel.local")
    JWT_EXPIRATION_HOURS = int(os.getenv("JWT_EXPIRATION_HOURS", "24"))