from django.core.exceptions import ValidationError


def validate_receipt(uploaded) -> None:
    if uploaded.size > 5 * 1024 * 1024:
        raise ValidationError("File must be smaller than 5 MB.")
    head = uploaded.read(8)
    uploaded.seek(0)
    valid = head.startswith((b"%PDF-", b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n"))
    if not valid:
        raise ValidationError("Upload must be a valid PDF, JPEG or PNG file.")
