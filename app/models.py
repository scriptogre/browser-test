"""TortoiseORM models for browser testing."""

from tortoise import fields
from tortoise.models import Model


class TestRun(Model):
    """A browser test run for a URL."""
    id = fields.IntField(pk=True)
    url = fields.CharField(max_length=2048)
    status = fields.CharField(max_length=20, default="pending")  # pending, running, completed, failed
    created_at = fields.DatetimeField(auto_now_add=True)

    results: fields.ReverseRelation["BrowserResult"]

    class Meta:
        table = "test_runs"


class BrowserResult(Model):
    """Result for a single browser in a test run."""
    id = fields.IntField(pk=True)
    test_run: fields.ForeignKeyRelation[TestRun] = fields.ForeignKeyField(
        "models.TestRun", related_name="results"
    )
    browser = fields.CharField(max_length=50)  # chrome, firefox, webkit, chrome-iphone, chrome-pixel
    status = fields.CharField(max_length=20, default="pending")  # pending, running, completed, failed
    video_path = fields.CharField(max_length=512, null=True)
    duration_ms = fields.IntField(null=True)
    error = fields.TextField(null=True)
    clicks_performed = fields.IntField(default=0)
    order = fields.IntField(default=0)  # For ordering results

    class Meta:
        table = "browser_results"
        ordering = ["order"]
