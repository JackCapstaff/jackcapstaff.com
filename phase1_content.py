"""Approved relaunch copy, prepared for an explicit CMS import."""

CONTENT = (
    {
        "page": "home", "section": "relaunch-introduction", "order": 10,
        "title": "Jack Capstaff",
        "content": (
            "<p>Jack Capstaff is a British conductor, composer and arranger with a passion for creating "
            "ambitious, engaging and imaginative musical experiences. Working across orchestras, brass "
            "bands, theatre and multimedia productions, his work brings together musical excellence, "
            "innovative programming and new ways of connecting audiences with live performance.</p>"
            "<p>Alongside his work as Principal Conductor of Derby Concert Orchestra, Jack works with "
            "ensembles across the UK, develops original concert productions and creates music for "
            "performance and publication.</p>"
        ),
    },
    {
        "page": "home", "section": "relaunch-highlights", "order": 20,
        "title": "Career highlights",
        "content": (
            "<ul><li><strong>Royal Albert Hall:</strong> National Brass Band Championships debut with "
            "Derwent Brass, 2026.</li><li><strong>RPS Inspiration Award:</strong> musical leadership "
            "of the winning ensemble, 2024.</li><li><strong>Principal Conductor:</strong> Derby Concert "
            "Orchestra, 2024–present.</li><li><strong>National recognition:</strong> BBCA conducting "
            "competition runner-up, 2018 and 2022.</li></ul>"
        ),
    },
    {
        "page": "biography", "section": "relaunch-biography", "order": 10,
        "title": "Music-making with imagination and purpose",
        "content": (
            "<p>Jack Capstaff is a conductor, composer and creative producer who works with ensembles "
            "to make ambitious, engaging musical experiences. From a concert or contest programme to a "
            "new arrangement or a fully imagined production, Jack brings musical preparation, creative "
            "ideas and a collaborative approach.</p>"
            "<h3>Conducting and musical direction</h3><p>Jack works with brass bands and orchestras on "
            "concerts, competitions and special projects. As Principal Conductor of Derby Concert Orchestra "
            "and a guest conductor with ensembles across the UK, he brings experience of a wide repertoire "
            "and a commitment to helping musicians communicate with their audiences.</p>"
            "<h3>Guest conducting, workshops and support</h3><p>Whether you are planning a single rehearsal, "
            "a concert or a longer project, Jack welcomes enquiries about guest conducting, workshops and "
            "musical consultancy. He also works as an adjudicator and supports the development of "
            "conductors and performers.</p>"
            "<h3>Composition and arrangements</h3><p>Jack creates original works and arrangements for "
            "a range of ensembles. Previous commissions include <em>Black Diamonds</em> for Carlton Main "
            "Frickley Colliery Band and <em>Fahla</em> for Sinfonia Newydd in collaboration with Artes Mundi. "
            "Projects and arrangements are subject to appropriate permissions.</p>"
            "<h3>Creative concerts and storytelling</h3><p>Jack develops concert experiences combining "
            "live music, narration, animation and visual storytelling. Working with Charlotte Capstaff "
            "and other collaborators, projects can be shaped around an ensemble, audience or idea. "
            "<em>The Snow Queen</em> was recorded by Carlton Main Frickley Colliery Band with narrator "
            "Frank Renton and animation by Charlotte.</p>"
            "<h3>Experience</h3><p>Jack studied composition and conducting at the Royal Welsh College of "
            "Music &amp; Drama and is Principal Conductor of Derby Concert Orchestra. During eight years "
            "as Music Director of Derwent Brass, he helped develop its concert and multimedia work; "
            "highlights included the band's 2024 Royal Philharmonic Society Inspiration Award and its "
            "first National Brass Band Championships appearance at the Royal Albert Hall in 2026. "
            "He was runner-up in the British Brass Band Conductors' Association conducting competition "
            "in 2018 and 2022.</p>"
            "<p><a href=\"/Contact.html?enquiry=conducting\">Discuss conducting, workshops or your next "
            "project</a> &middot; <a href=\"/bitesize/\">Explore Bitesize Box Office</a></p>"
        ),
    },
    {
        "page": "biography", "section": "relaunch-conducting-portfolio", "order": 20,
        "title": "Conducting portfolio",
        "content": (
            "<ul><li>Derby Concert Orchestra — Principal Conductor, 2024–present</li>"
            "<li>Derwent Brass — Musical Director, 2018–2026</li>"
            "<li>Rotherham Symphony Orchestra — Musical Director, 2023–2026</li>"
            "<li>Enderby Band — conducting engagements, 2026–present</li>"
            "<li>Carlton Main Frickley Colliery Band — collaborative and recording projects</li>"
            "<li>Yorkshire Imperial Band — musical direction, previous appointment</li>"
            "<li>Various UK ensembles — guest conducting and musical direction</li></ul>"
        ),
    },
    {
        "page": "biography", "section": "relaunch-creative-portfolio", "order": 30,
        "title": "Creative portfolio",
        "content": (
            "<p><strong>The Snow Queen:</strong> a musical retelling combining original music, narration "
            "and animation, recorded with Carlton Main Frickley Colliery Band and narrator Frank Renton, "
            "with animation by Charlotte Capstaff.</p>"
            "<p><strong>Peter and the Wolf:</strong> a brass band adaptation with visual storytelling "
            "and live narration, first performed in this format with Derwent Brass at Christmas Cracker 2026.</p>"
            "<p><strong>A Christmas Carol:</strong> an original musical interpretation combining live "
            "ensemble performance with narration and animated storytelling.</p>"
            "<p><strong>The Nutcracker:</strong> a storytelling-led adaptation of Tchaikovsky's ballet "
            "music for music and visuals.</p>"
            "<p><strong>Bitesize Broadway:</strong> creative programming, arrangements and condensed "
            "musical productions for concert audiences.</p>"
            "<p><strong>Música de los Muertos:</strong> classical repertoire inspired by the macabre, "
            "reimagined through jazz, big band and contemporary entertainment styles.</p>"
            "<p>Selected compositions and arrangements include <em>Black Diamonds</em>, <em>Fahla</em>, "
            "<em>The Minster</em>, <em>The Snow Queen</em>, <em>A Christmas Carol</em>, "
            "<em>Peter and the Wolf</em>, <em>Remember Me</em> and <em>Have Yourself a Merry Little Christmas</em>.</p>"
        ),
    },
    {
        "page": "biography", "section": "relaunch-in-development", "order": 40,
        "title": "Projects in development",
        "content": (
            "<p>These projects are in development; performers, venues, dates and permissions are not confirmed.</p>"
            "<ul><li><strong>Wicked — Orchestral Project:</strong> a concert adaptation exploring music "
            "and storytelling through orchestral performance.</li>"
            "<li><strong>Saint-Saëns — Symphony No. 3:</strong> a brass band arrangement of the Organ Symphony.</li>"
            "<li><strong>Holst — The Planets:</strong> a chamber orchestral edition conceived for "
            "immersive planetarium performances.</li>"
            "<li><strong>Peer Gynt:</strong> a condensed musical storytelling production based on "
            "Grieg's incidental music.</li></ul>"
        ),
    },
)


def prepare_import(db, page_content, user, apply=False):
    """Insert new blocks only; preserve existing blocks for manual recovery."""
    conflicts = [
        f"{item['page']}/{item['section']}"
        for item in CONTENT
        if page_content.query.filter_by(page=item["page"], section=item["section"]).first()
    ]
    if conflicts:
        raise ValueError("Import blocked: these blocks already exist: " + ", ".join(conflicts))

    existing = page_content.query.filter_by(page="biography", published=True).all()
    if apply:
        for block in existing:
            block.published = False
        for item in CONTENT:
            db.session.add(page_content(**item, published=True, author_id=user.id))
        db.session.commit()
    return existing
