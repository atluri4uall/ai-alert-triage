from triage.redact import redact


def test_redacts_password_in_connection_string():
    out = redact("connect postgres://app:hunter2@db:5432/orders failed")
    assert "hunter2" not in out
    assert "postgres://app:[REDACTED]@db" in out


def test_redacts_key_value_secrets():
    out = redact("token=abc123 password: s3cret api_key=XYZ")
    assert "abc123" not in out and "s3cret" not in out and "XYZ" not in out


def test_redacts_bearer_aws_key_and_jwt():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijklmnop"
    out = redact(f"Authorization: Bearer abc.def AKIAABCDEFGHIJKLMNOP {jwt}")
    assert "abc.def" not in out
    assert "AKIAABCDEFGHIJKLMNOP" not in out
    assert jwt not in out


def test_leaves_normal_lines_alone():
    line = "ERROR timeout calling payments after 5s"
    assert redact(line) == line
