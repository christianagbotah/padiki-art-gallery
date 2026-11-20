"""Read-only export of published WordPress content (no customers or orders)."""
import json
from pathlib import Path
import subprocess

ROOT = Path("/home/lightworld/webapps/padiki-wagtail/var/legacy")
ROOT.mkdir(parents=True, exist_ok=True)
P = "_i22p__"
image_path = f"""COALESCE((SELECT filemeta.meta_value FROM {P}postmeta featured
 JOIN {P}postmeta filemeta ON filemeta.post_id=CAST(featured.meta_value AS UNSIGNED) AND filemeta.meta_key='_wp_attached_file'
 WHERE featured.post_id=p.ID AND featured.meta_key='_thumbnail_id' LIMIT 1), '')"""
meta = lambda name: f"(SELECT m.meta_value FROM {P}postmeta m WHERE m.post_id=p.ID AND m.meta_key='{name}' LIMIT 1)"
tax = f"""COALESCE((SELECT GROUP_CONCAT(t.name SEPARATOR ', ') FROM {P}term_relationships rel
 JOIN {P}term_taxonomy tt ON tt.term_taxonomy_id=rel.term_taxonomy_id
 JOIN {P}terms t ON t.term_id=tt.term_id
 WHERE rel.object_id=p.ID AND tt.taxonomy IN ('product_cat','portfolio_category','category')), '')"""
columns = f"""'id',p.ID,'title',p.post_title,'slug',p.post_name,'content',p.post_content,
'excerpt',p.post_excerpt,'date',DATE_FORMAT(p.post_date,'%Y-%m-%d'),
'category',{tax},'image',{image_path},
'price',COALESCE({meta('_regular_price')},''),'sale_price',COALESCE({meta('_sale_price')},''),
'sku',COALESCE({meta('_sku')},''),'stock_status',COALESCE({meta('_stock_status')},'instock'),
'gallery',COALESCE({meta('_product_image_gallery')},'')"""
for name,types in [
    ("products", ["product"]),
    ("artworks", ["portfolio_page"]),
    ("stories", ["post"]),
    ("events", ["etn"]),
    ("pages", ["page"])
]:
    typelist = ",".join("'" + x + "'" for x in types)
    query = f"SELECT JSON_OBJECT({columns}) FROM {P}posts p WHERE p.post_type IN ({typelist}) AND p.post_status='publish' ORDER BY p.post_date ASC, p.ID ASC"
    r = subprocess.run(["/usr/local/apps/mariadb118/bin/mariadb", "-N", "--batch", "--raw", "lightworld_padiki_db", "-e", query], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(name + ": " + r.stderr[:300])
    records = []
    for line in r.stdout.splitlines():
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except ValueError as exc:
            raise RuntimeError(f"Could not parse {name} row: {exc}")
    path = ROOT / (name + ".json")
    path.write_text(json.dumps(records, ensure_ascii=False, indent=2))
    path.chmod(0o600)
    print(name, len(records), "published records")
