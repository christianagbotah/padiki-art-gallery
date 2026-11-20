"""Source-grounded re-edit of the two existing public editorial pages."""
from home.models import StandardPage

pages = {
"about": {
  "introduction": "A creative home for original African art, culture and stories worth preserving.",
  "body": """
<h2>Art with roots. Stories without borders.</h2>
<p>Padiki Art Gallery is an art space founded by Ghanaian visual artist and curator Sharon Dede Padi, whose work celebrates African culture, heritage and the experiences that connect us. The gallery officially opened in December 2022 and presents original paintings that carry meaning beyond the canvas.</p>
<p>Our collection moves between abstract expression, nature, cultural identity, feminism and the enduring stories of freedom. Each work invites people to pause, reflect and discover a different perspective.</p>
<h2>Art that belongs in our communities.</h2>
<p>Padiki paintings have found homes in Ghana and abroad, including the United Kingdom and Germany. The gallery has also produced art for hotels, businesses, offices and private spaces, bringing creative expression into places where people live and gather.</p>
<p>We believe art should be experienced as well as appreciated. Through workshops, painting competitions and Sip &amp; Paint sessions, Padiki creates opportunities for individuals, teams and communities to discover their own creativity.</p>
<p>Visit our gallery in Accra, explore an original painting or connect with us to discuss an artwork for your own space.</p>
""",
},
"meet-padiki": {
  "introduction": "Meet Sharon Dede Padi, the visual artist, curator and creative spirit behind Padiki Art Gallery.",
  "body": """
<h2>Sharon Dede Padi — Padiki</h2>
<p>Sharon Dede Padi, known as Padiki, is a Ghanaian visual artist and curator whose passion for painting has been part of her life for many years. Her professional background spans architecture, construction and project management, alongside a lasting commitment to the visual arts and cultural heritage.</p>
<p>She founded Padiki Art Gallery, officially launched in December 2022, to present art reflecting the richness of Ghanaian and African identities. Her paintings can be found in homes, offices, hotels and other spaces in Ghana and beyond.</p>
<h2>Preserving the stories we inherit.</h2>
<p>Her artistic practice explores heritage, identity and memory. For Padiki, art is a way to keep meaningful traditions and stories visible to future generations, and to invite audiences into conversations about what makes us who we are.</p>
<p>Through exhibitions, workshops and artistic collaborations, she continues to build a place for creativity and cultural expression in Accra.</p>
""",
}
}
for slug, values in pages.items():
    page = StandardPage.objects.filter(slug=slug).first()
    if page is None:
        print("Not found", slug)
        continue
    changed = False
    for field, value in values.items():
        if getattr(page, field) != value.strip():
            setattr(page, field, value.strip())
            changed = True
    if changed:
        page.save_revision().publish()
    print(slug, "updated" if changed else "unchanged")
