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
        "title": "Conductor, composer and creative producer",
        "content": (
            "<p>Jack Capstaff is a British conductor, composer, arranger and creative producer whose "
            "work spans orchestral, brass band, theatrical and contemporary music. His approach combines "
            "a commitment to musical excellence with a belief that live performance should inspire, "
            "engage and connect with audiences of all backgrounds.</p>"
            "<p>Having begun conducting at the age of fifteen, Jack went on to study composition and "
            "conducting at the Royal Welsh College of Music &amp; Drama. His subsequent professional "
            "development has included studies with Mark Heron and consultations with musicians including "
            "Frank Renton, Ray Farr and Philip Wilby. He was runner-up in the British Brass Band "
            "Conductors' Association conducting competitions in both 2018 and 2022, receiving the "
            "distinction of highest-placed UK entrant in 2022.</p>"
            "<p>Jack has held the position of Principal Conductor of Derby Concert Orchestra since 2024 "
            "and served as Music Director of Rotherham Symphony Orchestra between 2023 and 2026. "
            "His orchestral work encompasses a broad repertoire, from established symphonic masterworks "
            "to contemporary repertoire, musical theatre and innovative collaborative programmes.</p>"
            "<p>During eight years as Music Director of Derwent Brass, from 2018 to 2026, Jack helped "
            "lead the ensemble through a period of significant artistic and competitive development. "
            "Highlights included multiple contest victories, the band's first appearance at the National "
            "Brass Band Championships at the Royal Albert Hall and its receipt of the 2024 Royal "
            "Philharmonic Society Inspiration Award. His tenure was characterised by ambitious programming, "
            "theatrical collaborations, innovative entertainment performances and original multimedia productions.</p>"
            "<p>As a composer and arranger, Jack's work ranges from original concert repertoire and "
            "commissions to large-scale adaptations of orchestral and theatrical works. His commissions "
            "have included works for Carlton Main Frickley Colliery Band and Sinfonia Newydd in collaboration "
            "with Artes Mundi. His original adaptation of <em>The Snow Queen</em>, combining live music, "
            "narration and animation, was recorded by Carlton Main Frickley Colliery Band with narration "
            "by Frank Renton.</p>"
            "<p>Working in collaboration with Charlotte Capstaff, Jack continues to develop productions "
            "that bring together music, visual storytelling and technology. These projects seek to introduce "
            "new audiences to live music while offering established ensembles opportunities to explore "
            "different artistic and commercial possibilities.</p>"
            "<p>Alongside his conducting and creative practice, Jack has worked as an adjudicator, "
            "supporting the development of musicians and ensembles through competitions, workshops and "
            "educational initiatives.</p>"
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
