"""Initial Bitesize production copy; import only on an explicitly selected database."""
import json

from bitesize import PAGE, TEXT_FIELDS


PRODUCTIONS = (
    ("the-snow-queen", "The Snow Queen", "classics",
     "A musical retelling of Hans Christian Andersen's fairy tale, uniting original music, narration and animation. Recorded with Carlton Main Frickley Colliery Band and narrator Frank Renton, with animation by Charlotte Capstaff."),
    ("peter-and-the-wolf", "Peter and the Wolf", "classics",
     "A brass band adaptation of Prokofiev's musical tale, accompanied by visual storytelling and live narration. First performed in this format with Derwent Brass at Christmas Cracker 2026."),
    ("the-nutcracker", "The Nutcracker", "ballet",
     "A storytelling-led adaptation of Tchaikovsky's ballet music, bringing its imaginative world to life through music and visuals."),
    ("bitesize-broadway", "Bitesize Broadway", "broadway",
     "Musical theatre for concert audiences through creative programming, arrangements and condensed musical productions. Individual projects are subject to rights and availability."),
    ("wicked", "Bitesize Broadway: Wicked", "broadway",
     "A proposed concert project exploring the music and storytelling of Wicked. Availability and permissions must be confirmed before a production can be offered."),
    ("sweet-charity", "Bitesize Broadway: Sweet Charity", "broadway",
     "A proposed Bitesize Broadway project inspired by Sweet Charity. Availability and permissions must be confirmed before a production can be offered."),
    ("musica-de-los-muertos", "Música de los Muertos", "classics",
     "A creative exploration of classical repertoire inspired by the macabre, reimagined through jazz, big band and contemporary entertainment styles."),
)

MEDIA = {
    "the-snow-queen": ("OgF88qrOO1w", "OgF88qrOO1w"),
    "the-nutcracker": ("Cdmypifv8As", None),
    "wicked": ("OxtmZJkov8U", None),
    "sweet-charity": ("dycWirs6uDE", "dycWirs6uDE"),
    "musica-de-los-muertos": ("V7jeEM6rpAY", "V7jeEM6rpAY"),
}


def prepare_import(db, page_content, user, apply=False):
    conflicts = [slug for slug, *_ in PRODUCTIONS
                 if page_content.query.filter_by(page=PAGE, section=slug).first()]
    if conflicts:
        raise ValueError("Import blocked: production URL names already exist: " + ", ".join(conflicts))
    if apply:
        for order, (slug, title, category, synopsis) in enumerate(PRODUCTIONS):
            data = {field: "" for field in TEXT_FIELDS}
            data.update(category=category, synopsis=synopsis, duration="Approximately 30 minutes",
                        instrumentation="Brass band and vocalists", product_ids=[])
            video_id, image_id = MEDIA.get(slug, (None, None))
            db.session.add(page_content(page=PAGE, section=slug, title=title,
                                        content=json.dumps(data, ensure_ascii=False),
                                        youtube_embed_url=f"https://www.youtube.com/watch?v={video_id}" if video_id else None,
                                        image_url=f"https://i.ytimg.com/vi/{image_id}/hqdefault.jpg" if image_id else None,
                                        order=order, published=True, author_id=user.id))
        db.session.commit()
