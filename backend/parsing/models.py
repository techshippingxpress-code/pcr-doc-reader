import os
import uuid

from django.db import models


def upload_path(instance, filename):
    """Random name so user-supplied filenames never touch the disk."""
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f"uploads/{uuid.uuid4().hex}{ext}"


class CorrectionEvent(models.Model):
    """One edit session: the OCR blocks before and after the user's fixes.

    This is the labeled dataset the system learns from (dictionary fixes,
    LLM few-shot examples now; possible fine-tuning data later)."""

    document = models.ForeignKey('Document', on_delete=models.CASCADE, related_name='corrections')
    engine = models.CharField(max_length=64, blank=True, default='')
    before_blocks = models.JSONField(default=list)
    after_blocks = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Correction #{self.pk} on document #{self.document_id}'


class DictionaryEntry(models.Model):
    """A learned whole-word fix: OCR wrote `wrong`, the user corrected it to `right`."""

    wrong = models.CharField(max_length=200)
    right = models.CharField(max_length=200)
    count = models.PositiveIntegerField(default=1)  # in how many edit sessions it was corrected
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-count', '-updated_at']
        constraints = [models.UniqueConstraint(fields=['wrong', 'right'], name='uniq_dictionary_pair')]

    def __str__(self):
        return f'{self.wrong!r} -> {self.right!r} (x{self.count})'


class Document(models.Model):
    """One uploaded file and what the OCR service found in it.

    `blocks` is the editable, normalised content, in reading order. Each block is
    {"page": int, "type": str, "text": str, "rows": list[list[str]] | None, "box": [x1, y1, x2, y2] | None};
    table blocks carry `rows`, every other block carries `text`. `box` is the block's position on
    its page as fractions (0-1) of the page width/height, so it works at any display size.
    """

    original_filename = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=100, blank=True)
    file = models.FileField(upload_to=upload_path, blank=True)  # the original upload
    page_count = models.PositiveIntegerField(default=1)
    ocr_engine = models.CharField(max_length=64, blank=True, default='')  # engine that produced blocks
    blocks = models.JSONField(default=list)
    insights = models.JSONField(default=list, blank=True)  # optional extra checks, see services/insights.py
    raw_response = models.JSONField(default=dict, blank=True)  # full OCR response, kept for debugging
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Document #{self.pk} ({self.original_filename or "unnamed"})'

    @property
    def needs_review(self) -> bool:
        return any(i.get('warnings') for i in self.insights)

    @property
    def snippet(self) -> str:
        for b in self.blocks:
            if b.get('type') != 'table' and b.get('text', '').strip():
                return b['text'].strip().replace('\n', ' ')[:120]
        return ''
