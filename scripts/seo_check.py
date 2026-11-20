from html.parser import HTMLParser
import subprocess
import json

class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_ld = False
        self.scripts = []
        self.meta = {}
        self.errors = []
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag == "script" and d.get("type") == "application/ld+json":
            self.in_ld = True
            self.scripts.append("")
        if tag=="meta" and d.get("property"):
            self.meta[d.get("property")]=d.get("content","")
    def handle_endtag(self,tag):
        if tag=="script":
            self.in_ld=False
    def handle_data(self,data):
        if self.in_ld:
            self.scripts[-1]+=data

paths=[
 "/", "/about/", "/meet-padiki/","/shop/","/journal/",
 "/journal/padiki-explains-her-eco-art-live-painting-at-the-launch-of-ghana-cultural-forum-creative-ecosystem/",
 "/artwork/batakari/","/events/", "/events/chalewote-festival-2023/"
]
for path in paths:
    try:
        body=subprocess.check_output(["curl","-sSL","--max-time","14",
            "https://padikiartgallery.com"+path]).decode()
        parser=PageParser()
        parser.feed(body)
        labels=[]
        for script in parser.scripts:
            try:
                data=json.loads(script)
                labels.append(data.get("@type"))
            except Exception as exc:
                parser.errors.append(str(exc)[:90])
        print(path, "schema=",labels,"errors=",parser.errors,
              "ogimage=",bool(parser.meta.get("og:image")))
    except Exception as exc:
        print(path,"HTTP ERROR",str(exc)[:90])
