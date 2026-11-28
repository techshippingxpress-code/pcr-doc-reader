from django.contrib import admin

from .models import Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('id', 'original_filename', 'page_count', 'needs_review', 'created_at')
    readonly_fields = ('raw_response', 'created_at')
