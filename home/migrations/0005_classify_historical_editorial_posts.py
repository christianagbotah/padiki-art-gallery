from django.db import migrations

LEGACY_KINDS = {
    2290: 'media',
    2292: 'media',
    2374: 'news',
    2376: 'news',
    2382: 'news',
    2454: 'news',
    2463: 'news',
    2471: 'news',
    2486: 'news',
    2630: 'features',
    2650: 'news',
    2685: 'gallery',
    2828: 'events',
    2852: 'events',
    2888: 'events',
    2889: 'gallery',
    2890: 'gallery',
    2940: 'events',
    2978: 'events',
    2991: 'gallery',
    3034: 'gallery',
    3051: 'gallery',
    3086: 'gallery',
    3102: 'gallery',
    3113: 'events',
    3142: 'media',
    3151: 'events',
    3157: 'media',
    3161: 'gallery',
    3168: 'events',
    3193: 'events',
    3215: 'gallery',
    3224: 'events',
    3232: 'gallery',
    3237: 'media',
    3247: 'events',
    3256: 'events',
    3289: 'media',
    3294: 'news',
    3302: 'gallery',
    3308: 'news',
    3315: 'news',
    3319: 'features',
    3359: 'gallery',
    3363: 'media',
    3373: 'gallery',
    3386: 'gallery',
    3395: 'features',
    3404: 'events',
    3408: 'events',
    3413: 'features',
    3424: 'gallery',
    3444: 'events',
    3448: 'media',
    3465: 'news',
    3483: 'media',
    3507: 'gallery',
    3578: 'events',
    3595: 'events',
    3600: 'media',
}

def assign_historical_editorial_sections(apps, schema_editor):
    Article = apps.get_model('home', 'ArticlePage')
    db = schema_editor.connection.alias
    for old_id, kind in LEGACY_KINDS.items():
        Article.objects.using(db).filter(legacy_wp_id=old_id).update(editorial_kind=kind)

class Migration(migrations.Migration):
    dependencies = [('home', '0004_articlepage_editorial_kind')]
    operations = [migrations.RunPython(assign_historical_editorial_sections, migrations.RunPython.noop)]
