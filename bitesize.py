"""Editable Bitesize Box Office showcase using existing CMS content blocks."""
import json
import re
import secrets
from functools import wraps
from urllib.parse import urlparse

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required


bitesize_bp = Blueprint("bitesize", __name__, url_prefix="/bitesize")
PAGE = "bitesize-production"
CATEGORIES = {
    "ballet": "Bitesize Ballet",
    "broadway": "Bitesize Broadway",
    "classics": "Bitesize Classics",
}
PRODUCTION_ARTWORK = {
    "peter-and-the-wolf": "/images/bitesize-peter-wolf.jpg",
    "the-nutcracker": "/images/bitesize-nutcracker.jpg",
    "bitesize-broadway": "/images/bitesize-broadway.jpg",
    "wicked": "/images/bitesize-wicked.jpg",
}
DEFAULT_ARTWORK = "/images/royal-albert-hall-conducting.jpg"
TEXT_FIELDS = ("synopsis", "duration", "instrumentation", "difficulty", "editions", "requirements")
SLUG_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _editor_required(function):
    @wraps(function)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_editor():
            abort(403)
        return function(*args, **kwargs)
    return wrapped


def _decode(block):
    try:
        data = json.loads(block.content or "")
        if (not isinstance(data, dict) or data.get("category") not in CATEGORIES
                or any(not isinstance(data.get(field), str) for field in TEXT_FIELDS)
                or not isinstance(data.get("product_ids"), list)
                or any(type(value) is not int or value < 1 for value in data["product_ids"])):
            raise ValueError("Invalid production fields")
    except (ValueError, TypeError):
        current_app.logger.exception("Invalid Bitesize production content for block %s", block.id)
        abort(500, description="A production could not be displayed. Please contact the site administrator.")
    return data


def _published_blocks():
    return current_app.PageContent.query.filter_by(page=PAGE, published=True).order_by(
        current_app.PageContent.order, current_app.PageContent.id
    ).all()


def _linked_products(ids):
    if not ids:
        return []
    product = current_app.Product
    return product.query.filter(product.id.in_(ids), product.published.is_(True),
                                (product.has_pdf.is_(True) | product.has_print.is_(True))).all()


@bitesize_bp.get("/")
def index():
    productions = [(block, _decode(block)) for block in _published_blocks()]
    return render_template("bitesize/index.html", productions=productions, categories=CATEGORIES,
                           production_artwork=PRODUCTION_ARTWORK, default_artwork=DEFAULT_ARTWORK)


@bitesize_bp.get("/<slug>/")
def production(slug):
    block = current_app.PageContent.query.filter_by(page=PAGE, section=slug, published=True).first_or_404()
    data = _decode(block)
    video = current_app.normalize_youtube_embed_url(block.youtube_embed_url)
    return render_template("bitesize/production.html", block=block, data=data,
                           categories=CATEGORIES, products=_linked_products(data["product_ids"]), video=video,
                           production_artwork=PRODUCTION_ARTWORK, default_artwork=DEFAULT_ARTWORK)


@bitesize_bp.get("/manage/")
@_editor_required
def manage():
    blocks = current_app.PageContent.query.filter_by(page=PAGE).order_by(
        current_app.PageContent.order, current_app.PageContent.id
    ).all()
    return render_template("bitesize/manage.html", productions=[(block, _decode(block)) for block in blocks],
                           categories=CATEGORIES)


@bitesize_bp.route("/manage/new/", methods=["GET", "POST"])
@bitesize_bp.route("/manage/<int:block_id>/edit/", methods=["GET", "POST"])
@_editor_required
def edit(block_id=None):
    block = None
    if block_id is not None:
        block = current_app.PageContent.query.filter_by(id=block_id, page=PAGE).first_or_404()
    data = _decode(block) if block else {**{field: "" for field in TEXT_FIELDS}, "category": "", "product_ids": []}
    existing_product_ids = set(data["product_ids"])
    product = current_app.Product
    products = product.query.filter(
        (product.published.is_(True) & (product.has_pdf.is_(True) | product.has_print.is_(True)))
        | product.id.in_(existing_product_ids)
    ).order_by(product.title).all()
    if request.method == "POST":
        token = session.get("bitesize_form_token", "")
        if not token or not secrets.compare_digest(token, request.form.get("form_token", "")):
            abort(400, description="Form expired. Reload the page and try again.")
        title = request.form.get("title", "").strip()
        slug = block.section if block else request.form.get("slug", "").strip()
        category = request.form.get("category", "")
        image = request.form.get("image_url", "").strip()
        video = request.form.get("youtube_url", "").strip()
        data = {field: request.form.get(field, "").strip() for field in TEXT_FIELDS}
        data["category"] = category
        product_values = request.form.getlist("products")
        errors = []
        if not title or len(title) > 255:
            errors.append("Enter a title of up to 255 characters.")
        if not SLUG_PATTERN.fullmatch(slug) or len(slug) > 100 or slug == "manage":
            errors.append("Use a unique URL name containing lowercase letters, numbers and hyphens.")
        if not block and current_app.PageContent.query.filter_by(page=PAGE, section=slug).first():
            errors.append("That production URL name is already in use.")
        if category not in CATEGORIES:
            errors.append("Choose a category.")
        if not data["synopsis"] or any(len(value) > 10000 for value in data.values() if isinstance(value, str)):
            errors.append("Enter a synopsis and keep each description below 10,000 characters.")
        parsed = urlparse(image)
        if image and not (image.startswith(("/images/", "/assets/")) or
                          (parsed.scheme == "https" and parsed.netloc)):
            errors.append("Artwork must use an HTTPS URL or a local /images/ or /assets/ path.")
        if len(image) > 512 or len(video) > 512:
            errors.append("Image and video links must be 512 characters or fewer.")
        if video and not current_app.normalize_youtube_embed_url(video):
            errors.append("Enter a valid YouTube video URL.")
        if any(not value.isdigit() or int(value) < 1 for value in product_values):
            errors.append("Select valid products.")
            data["product_ids"] = []
        else:
            data["product_ids"] = list(dict.fromkeys(int(value) for value in product_values))
            new_ids = set(data["product_ids"]) - existing_product_ids
            if len(_linked_products(new_ids)) != len(new_ids):
                errors.append("Choose only published products with an available format.")
        try:
            order = int(request.form.get("order", "0"))
            if not 0 <= order <= 100000:
                raise ValueError
        except ValueError:
            order = 0
            errors.append("Enter an order from 0 to 100000.")
        if not errors:
            if block is None:
                block = current_app.PageContent(page=PAGE, section=slug, author_id=current_user.id)
                current_app.db.session.add(block)
            block.title = title
            block.content = json.dumps(data, ensure_ascii=False)
            block.image_url = image or None
            block.youtube_embed_url = video or None
            block.order = order
            block.published = request.form.get("published") == "on"
            current_app.db.session.commit()
            flash("Production saved.", "success")
            return redirect(url_for("bitesize.manage"))
        for error in errors:
            flash(error, "warning")
        return render_template("bitesize/edit.html", block=block, data=data, products=products,
                               categories=CATEGORIES, values=request.form, form_token=token), 400
    token = secrets.token_urlsafe(32)
    session["bitesize_form_token"] = token
    return render_template("bitesize/edit.html", block=block, data=data, products=products,
                           categories=CATEGORIES, values=None, form_token=token)
