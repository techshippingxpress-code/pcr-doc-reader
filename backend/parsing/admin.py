from django.contrib import admin

from .models import CorrectionEvent, DictionaryEntry, Document


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ('id', 'original_filename', 'page_count', 'needs_review', 'created_at')
    readonly_fields = ('raw_response', 'created_at')


@admin.register(CorrectionEvent)
class CorrectionEventAdmin(admin.ModelAdmin):
    list_display = ('id', 'document', 'engine', 'created_at')
    readonly_fields = ('document', 'engine', 'created_at')


@admin.register(DictionaryEntry)
class DictionaryEntryAdmin(admin.ModelAdmin):
    list_display = ('wrong', 'right', 'count', 'updated_at')
    search_fields = ('wrong', 'right')
