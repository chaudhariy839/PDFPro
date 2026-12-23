
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, send_from_directory, send_file
)
from werkzeug.utils import secure_filename
from pypdf import PdfReader, PdfWriter
from PIL import Image
from io import BytesIO
from pathlib import Path
import fitz
import uuid
import json

# --------------------------------------------------
# FOLDER SETTINGS
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = BASE_DIR / "app" / "templates"
FRONTEND_DIR = BASE_DIR / "frontend"
UPLOAD_DIR = BASE_DIR / "uploads"
PROCESSED_DIR = BASE_DIR / "processed"

UPLOAD_DIR.mkdir(exist_ok=True)
PROCESSED_DIR.mkdir(exist_ok=True)

# --------------------------------------------------
# FLASK SETTINGS
# --------------------------------------------------

app = Flask(
    __name__,
    template_folder=str(TEMPLATE_DIR),
    static_folder=str(FRONTEND_DIR),
    static_url_path="/static"
)

app.secret_key = "change-this-to-a-long-random-secret"
app.config["MAX_CONTENT_LENGTH"] = 30 * 1024 * 1024

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg"}


# --------------------------------------------------
# HELPER FUNCTIONS
# --------------------------------------------------

def unique_name(original_name, suffix=".pdf"):
    safe = secure_filename(Path(original_name).stem) or "document"
    return f"{safe}_{uuid.uuid4().hex[:8]}{suffix}"


def get_pdf_bytes(upload):
    if not upload or not upload.filename:
        raise ValueError("Please select a PDF file.")

    if Path(upload.filename).suffix.lower() != ".pdf":
        raise ValueError("Only PDF files are accepted.")

    data = upload.read()

    if not data.startswith(b"%PDF-"):
        raise ValueError("The selected file is not a valid PDF.")

    return data


def read_pdf(upload):
    data = get_pdf_bytes(upload)
    reader = PdfReader(BytesIO(data))

    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported.")

    if len(reader.pages) == 0:
        raise ValueError("This PDF has no pages.")

    return reader


def save_pdf(writer, original_name):
    filename = unique_name(original_name)
    output_path = PROCESSED_DIR / filename

    with output_path.open("wb") as file:
        writer.write(file)

    return filename


def parse_page_ranges(value, total_pages):
    pages = set()

    for part in value.split(","):
        part = part.strip()

        if not part:
            continue

        if "-" in part:
            start_text, end_text = part.split("-", 1)

            if not start_text.strip().isdigit() or not end_text.strip().isdigit():
                raise ValueError("Enter page ranges like 1-3,5.")

            start = int(start_text)
            end = int(end_text)

            if start > end:
                raise ValueError("The start page cannot be greater than the end page.")

            selected = range(start, end + 1)

        else:
            if not part.isdigit():
                raise ValueError("Enter page numbers like 1,3,5.")

            selected = [int(part)]

        for page in selected:
            if page < 1 or page > total_pages:
                raise ValueError(
                    f"Page numbers must be between 1 and {total_pages}."
                )

            pages.add(page - 1)

    if not pages:
        raise ValueError("Please enter at least one page number.")

    return sorted(pages)


def processed_preview(filename):
    return redirect(
        url_for(
            "preview",
            source="processed",
            filename=filename
        )
    )


# --------------------------------------------------
# HOME
# --------------------------------------------------

@app.route("/")
def home():
    return render_template("index.html")


# --------------------------------------------------
# UPLOAD PDF
# --------------------------------------------------

@app.route("/upload", methods=["POST"])
def upload():
    try:
        file = request.files.get("file")
        data = get_pdf_bytes(file)

        filename = unique_name(file.filename)
        (UPLOAD_DIR / filename).write_bytes(data)

        flash("PDF uploaded successfully.", "success")

        return redirect(
            url_for(
                "preview",
                source="uploads",
                filename=filename
            )
        )

    except Exception as error:
        flash(str(error), "error")
        return redirect(url_for("home"))


# --------------------------------------------------
# MERGE PDF
# --------------------------------------------------

@app.route("/merge", methods=["GET", "POST"])
def merge():
    if request.method == "POST":
        try:
            files = request.files.getlist("files")

            if len([f for f in files if f.filename]) < 2:
                raise ValueError("Select at least two PDF files to merge.")

            writer = PdfWriter()

            for file in files:
                if not file.filename:
                    continue

                reader = read_pdf(file)

                for page in reader.pages:
                    writer.add_page(page)

            filename = save_pdf(writer, "merged")

            flash("PDF files merged successfully.", "success")
            return processed_preview(filename)

        except Exception as error:
            flash(str(error), "error")

    return render_template("tool.html", tool="merge")


# --------------------------------------------------
# SPLIT PDF
# --------------------------------------------------

@app.route("/split", methods=["GET", "POST"])
def split():
    if request.method == "POST":
        try:
            file = request.files.get("file")
            reader = read_pdf(file)

            page_range = request.form.get("pages", "")
            selected_pages = parse_page_ranges(
                page_range,
                len(reader.pages)
            )

            writer = PdfWriter()

            for page_index in selected_pages:
                writer.add_page(reader.pages[page_index])

            filename = save_pdf(writer, "split")

            flash("Selected pages extracted successfully.", "success")
            return processed_preview(filename)

        except Exception as error:
            flash(str(error), "error")

    return render_template("tool.html", tool="split")


# --------------------------------------------------
# REORDER PDF
# --------------------------------------------------

@app.route("/reorder", methods=["GET", "POST"])
def reorder():
    if request.method == "POST":
        try:
            file = request.files.get("file")
            reader = read_pdf(file)

            order_text = request.form.get("order", "")

            order = [
                int(item.strip())
                for item in order_text.split(",")
                if item.strip()
            ]

            total = len(reader.pages)

            if len(order) != total:
                raise ValueError(
                    f"Enter all {total} page numbers exactly once."
                )

            if sorted(order) != list(range(1, total + 1)):
                raise ValueError(
                    f"Use each page number from 1 to {total} exactly once."
                )

            writer = PdfWriter()

            for page_number in order:
                writer.add_page(reader.pages[page_number - 1])

            filename = save_pdf(writer, "reordered")

            flash("PDF pages reordered successfully.", "success")
            return processed_preview(filename)

        except Exception as error:
            flash(str(error), "error")

    return render_template("tool.html", tool="reorder")


# --------------------------------------------------
# EDIT PDF
# --------------------------------------------------

@app.route("/edit", methods=["GET", "POST"])
def edit():
    if request.method == "POST":
        try:
            file = request.files.get("file")
            data = get_pdf_bytes(file)

            text = request.form.get("text", "").strip()
            page_number = int(request.form.get("page", "1"))
            x = float(request.form.get("x", "50"))
            y = float(request.form.get("y", "80"))

            if not text:
                raise ValueError("Enter the text you want to add.")

            document = fitz.open(stream=data, filetype="pdf")

            if page_number < 1 or page_number > len(document):
                raise ValueError(
                    f"Choose a page between 1 and {len(document)}."
                )

            page = document[page_number - 1]

            if x < 0 or y < 0 or x > page.rect.width or y > page.rect.height:
                document.close()
                raise ValueError("Text position is outside the selected page.")

            page.insert_text(
                (x, y),
                text,
                fontsize=12,
                color=(0, 0, 0)
            )

            output = document.tobytes(
                garbage=4,
                deflate=True
            )
            document.close()

            filename = unique_name("edited")
            (PROCESSED_DIR / filename).write_bytes(output)

            flash("Text added to PDF successfully.", "success")
            return processed_preview(filename)

        except Exception as error:
            flash(str(error), "error")

    return render_template("tool.html", tool="edit")


# --------------------------------------------------
# COMPRESS PDF
# --------------------------------------------------


@app.route("/compress", methods=["GET", "POST"])
def compress():

    TARGET_SIZE = 1024 * 1024  # 1024 KB = 1 MB

    if request.method == "GET":
        return render_template("compress.html")

    try:
        file = request.files.get("file")
        original_data = get_pdf_bytes(file)

        original_size = len(original_data)

        # If already below target, preserve the original PDF.
        if original_size <= TARGET_SIZE:
            compressed_data = original_data
            message = "Your PDF is already below the 1024 KB target."

        else:
            source = fitz.open(
                stream=original_data,
                filetype="pdf"
            )

            # Try progressively smaller image settings.
            settings = [
                (150, 85),
                (130, 80),
                (110, 75),
                (100, 70),
                (90, 65),
                (80, 60),
                (72, 55),
                (60, 45),
                (50, 35)
            ]

            best_data = None

            for dpi, quality in settings:

                output_document = fitz.open()

                for page_number in range(len(source)):

                    original_page = source[page_number]
                    page_rect = original_page.rect

                    scale = dpi / 72

                    pixmap = original_page.get_pixmap(
                        matrix=fitz.Matrix(scale, scale),
                        alpha=False
                    )

                    image = Image.open(
                        BytesIO(pixmap.tobytes("png"))
                    ).convert("RGB")

                    image_buffer = BytesIO()

                    image.save(
                        image_buffer,
                        format="JPEG",
                        quality=quality,
                        optimize=True
                    )

                    new_page = output_document.new_page(
                        width=page_rect.width,
                        height=page_rect.height
                    )

                    new_page.insert_image(
                        new_page.rect,
                        stream=image_buffer.getvalue()
                    )

                    image.close()
                    image_buffer.close()

                candidate_data = output_document.tobytes(
                    garbage=4,
                    deflate=True,
                    clean=True
                )

                output_document.close()

                if (
                    best_data is None
                    or len(candidate_data) < len(best_data)
                ):
                    best_data = candidate_data

                if len(candidate_data) <= TARGET_SIZE:
                    best_data = candidate_data
                    break

            source.close()

            compressed_data = best_data

            if len(compressed_data) <= TARGET_SIZE:
                message = "Target size of 1024 KB achieved."
            else:
                message = (
                    "The PDF was compressed, but the 1024 KB target "
                    "could not be reached. This is the smallest result "
                    "found with the available settings."
                )

        # Save compressed PDF in the existing processed folder.
        filename = unique_name("compressed")

        output_path = PROCESSED_DIR / filename
        output_path.write_bytes(compressed_data)

        compressed_size = len(compressed_data)

        reduction = (
            (original_size - compressed_size) / original_size
        ) * 100

        if original_size <= TARGET_SIZE:
            reduction = 0

        return render_template(
            "compress_result.html",
            filename=filename,
            original_size=round(original_size / 1024, 2),
            compressed_size=round(compressed_size / 1024, 2),
            reduction=round(reduction, 2),
            target_reached=compressed_size <= TARGET_SIZE,
            message=message
        )

    except Exception as error:
        flash(str(error), "error")
        return redirect(url_for("compress"))



# --------------------------------------------------
# CONVERT PDF / IMAGES
# --------------------------------------------------

@app.route("/convert", methods=["GET", "POST"])
def convert():
    if request.method == "POST":
        try:
            conversion_type = request.form.get("conversion_type")

            # PDF TO PNG
            if conversion_type == "pdf_to_png":
                file = request.files.get("file")
                data = get_pdf_bytes(file)

                document = fitz.open(
                    stream=data,
                    filetype="pdf"
                )

                if len(document) == 0:
                    document.close()
                    raise ValueError("This PDF has no pages.")

                page = document[0]

                pixmap = page.get_pixmap(
                    matrix=fitz.Matrix(2, 2),
                    alpha=False
                )

                png_data = pixmap.tobytes("png")
                document.close()

                return send_file(
                    BytesIO(png_data),
                    mimetype="image/png",
                    as_attachment=True,
                    download_name="converted-page.png"
                )

            # IMAGES TO PDF
            if conversion_type == "images_to_pdf":
                files = request.files.getlist("images")

                if not files or not any(f.filename for f in files):
                    raise ValueError(
                        "Select at least one JPG or PNG image."
                    )

                images = []

                for file in files:
                    if not file.filename:
                        continue

                    extension = Path(file.filename).suffix.lower()

                    if extension not in ALLOWED_IMAGE_EXTENSIONS:
                        raise ValueError(
                            "Only JPG and PNG images are supported."
                        )

                    image = Image.open(file.stream).convert("RGB")
                    images.append(image)

                if not images:
                    raise ValueError("No valid images were selected.")

                output = BytesIO()

                images[0].save(
                    output,
                    format="PDF",
                    save_all=True,
                    append_images=images[1:]
                )

                output.seek(0)

                filename = unique_name("images_converted")
                (PROCESSED_DIR / filename).write_bytes(
                    output.getvalue()
                )

                for image in images:
                    image.close()

                flash(
                    "Images converted into PDF successfully.",
                    "success"
                )

                return processed_preview(filename)

            raise ValueError("Choose a valid conversion type.")

        except Exception as error:
            flash(str(error), "error")

    return render_template("tool.html", tool="convert")


# --------------------------------------------------
# DOWNLOAD HISTORY
# --------------------------------------------------

@app.route("/history")
def history():
    files = []

    for path in sorted(
        PROCESSED_DIR.glob("*.pdf"),
        key=lambda item: item.stat().st_mtime,
        reverse=True
    ):
        files.append({
            "name": path.name,
            "size": round(path.stat().st_size / 1024, 2),
            "date": path.stat().st_mtime
        })

    return render_template(
        "history.html",
        files=files
    )


# --------------------------------------------------
# PREVIEW PDF
# --------------------------------------------------

@app.route("/preview/<source>/<filename>")
def preview(source, filename):

    if source not in ("uploads", "processed"):
        flash("Invalid file location.", "error")
        return redirect(url_for("home"))

    folder = UPLOAD_DIR if source == "uploads" else PROCESSED_DIR

    safe_name = secure_filename(filename)
    path = folder / safe_name

    if not path.is_file():
        flash("The requested PDF was not found.", "error")
        return redirect(url_for("home"))

    return render_template(
        "preview.html",
        filename=safe_name,
        source=source
    )


# --------------------------------------------------
# DISPLAY PDF IN BROWSER
# --------------------------------------------------

@app.route("/view/<source>/<filename>")
def view_pdf(source, filename):

    if source not in ("uploads", "processed"):
        return "Invalid file location.", 400

    folder = UPLOAD_DIR if source == "uploads" else PROCESSED_DIR

    safe_name = secure_filename(filename)
    path = folder / safe_name

    if not path.is_file():
        return "File not found.", 404

    return send_from_directory(
        folder,
        safe_name,
        mimetype="application/pdf",
        as_attachment=False
    )


# --------------------------------------------------
# DOWNLOAD PDF
# --------------------------------------------------

@app.route("/download/<filename>")
def download(filename):

    safe_name = secure_filename(filename)
    path = PROCESSED_DIR / safe_name

    if not path.is_file():
        flash("Download file not found.", "error")
        return redirect(url_for("history"))

    return send_from_directory(
        PROCESSED_DIR,
        safe_name,
        as_attachment=True
    )


# --------------------------------------------------
# FILE SIZE ERROR
# --------------------------------------------------

@app.errorhandler(413)
def file_too_large(error):
    flash(
        "File is too large. Maximum upload size is 30 MB.",
        "error"
    )
    return redirect(url_for("home"))


# ==========================================
# PDFPRO - WORD LIKE PDF EDITOR
# ==========================================

@app.route("/editor", methods=["GET"])
def editor():
    return render_template("editor.html", paragraphs=None)


@app.route("/editor/load", methods=["POST"])
def editor_load():
    file = request.files.get("file")

    if not file or not file.filename.lower().endswith(".pdf"):
        flash("Please select a valid PDF file.", "error")
        return redirect(url_for("editor"))

    try:
        pdf_data = file.read()
        source = fitz.open(stream=pdf_data, filetype="pdf")

        paragraphs = []

        for page_number, page in enumerate(source):
            blocks = page.get_text("dict")["blocks"]

            for block in blocks:
                if block.get("type") != 0:
                    continue

                lines = []

                for line in block.get("lines", []):
                    line_text = "".join(
                        span.get("text", "")
                        for span in line.get("spans", [])
                    )
                    if line_text.strip():
                        lines.append(line_text.strip())

                paragraph_text = " ".join(lines).strip()

                if paragraph_text:
                    paragraphs.append({
                        "text": paragraph_text,
                        "font_size": 11
                    })

        source.close()

        if not paragraphs:
            flash("No selectable text found. This PDF may be scanned.", "error")
            return redirect(url_for("editor"))

        return render_template(
            "editor.html",
            paragraphs=paragraphs
        )

    except Exception as error:
        flash(f"Could not open PDF: {error}", "error")
        return redirect(url_for("editor"))


@app.route("/editor/save", methods=["POST"])
def editor_save():
    try:
        data = request.get_json(silent=True) or {}
        paragraphs = data.get("paragraphs", [])

        if not paragraphs:
            return {"success": False, "message": "No text to save."}, 400

        output = fitz.open()

        page_width = 595
        page_height = 842
        margin = 55
        usable_width = page_width - (margin * 2)

        page = output.new_page(width=page_width, height=page_height)
        y = margin

        for item in paragraphs:
            text = str(item.get("text", "")).strip()

            if not text:
                continue

            try:
                font_size = float(item.get("font_size", 11))
            except (ValueError, TypeError):
                font_size = 11

            font_size = max(8, min(font_size, 36))

            paragraph_height = max(45, len(text) * font_size * 0.12)
            paragraph_height = min(paragraph_height, 650)

            if y + paragraph_height > page_height - margin:
                page = output.new_page(
                    width=page_width,
                    height=page_height
                )
                y = margin

            box = fitz.Rect(
                margin,
                y,
                page_width - margin,
                page_height - margin
            )

            remaining = page.insert_textbox(
                box,
                text,
                fontname="helv",
                fontsize=font_size,
                color=(0.12, 0.16, 0.22),
                lineheight=1.35
            )

            if remaining < 0:
                # Try again on a fresh page for long paragraphs.
                page = output.new_page(
                    width=page_width,
                    height=page_height
                )
                y = margin

                box = fitz.Rect(
                    margin,
                    y,
                    page_width - margin,
                    page_height - margin
                )

                remaining = page.insert_textbox(
                    box,
                    text,
                    fontname="helv",
                    fontsize=max(8, font_size - 1),
                    color=(0.12, 0.16, 0.22),
                    lineheight=1.35
                )

            if remaining < 0:
                raise ValueError(
                    "A paragraph is too long to fit. Please split it into smaller paragraphs."
                )

            y = page_height - margin - remaining + 18

        filename = unique_name("edited")
        output_path = PROCESSED_DIR / filename

        output.save(output_path)
        output.close()

        return {
            "success": True,
            "filename": filename,
            "download_url": url_for("download", filename=filename),
            "preview_url": url_for(
                "preview",
                source="processed",
                filename=filename
            )
        }

    except Exception as error:
        return {
            "success": False,
            "message": str(error)
        }, 500


# --------------------------------------------------
# RUN APPLICATION - KEEP THIS AT THE VERY END
# --------------------------------------------------

if __name__ == "__main__":
    app.run(debug=True)
