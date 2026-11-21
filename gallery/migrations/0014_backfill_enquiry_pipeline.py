"""Preserve prior contact and refund enquiries in the new staff workflow."""
import uuid
from django.db import migrations
from django.utils import timezone


def backfill(apps, schema_editor):
    Enquiry = apps.get_model('gallery', 'Enquiry')
    for item in Enquiry.objects.filter(reference__isnull=True).iterator():
        source = 'refund' if item.subject.startswith('Refund enquiry for ') else (
            'artwork' if item.subject.startswith('Artwork enquiry:') else 'contact'
        )
        Enquiry.objects.filter(pk=item.pk).update(
            reference='PAD-LEAD-' + timezone.now().strftime('%y%m%d') + '-' + uuid.uuid4().hex[:8].upper(),
            source=source, status='closed' if item.handled else 'new'
        )


class Migration(migrations.Migration):
    dependencies = [('gallery', '0013_enquiryactivity_enquiry_artwork_enquiry_assigned_to_and_more')]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
