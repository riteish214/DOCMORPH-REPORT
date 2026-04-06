import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / '.env')
except ImportError:
    pass

import secrets
import time
from datetime import datetime, timedelta
from flask import Flask, render_template, request, send_file, jsonify, url_for
from werkzeug.utils import secure_filename
from PyPDF2 import PdfReader, PdfWriter
from docx import Document
from pptx import Presentation
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
import io
import logging
import shutil

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- Optional heavy imports: fail gracefully so the app still starts ---

try:
    from pdf2docx import Converter as PDF2DOCXConverter
    _PDF2DOCX_AVAILABLE = True
except Exception:
    _PDF2DOCX_AVAILABLE = False
    logger.warning("pdf2docx unavailable; PDF->DOCX will use fallback text extraction.")

try:
    from pdf2image import convert_from_path as _convert_from_path
    import pytesseract as _pytesseract
    _OCR_AVAILABLE = True
except Exception:
    _OCR_AVAILABLE = False
    logger.warning("pytesseract/pdf2image unavailable; OCR disabled.")

from utils.code_manager import generate_code, register_file, register_text, get_file_info, delete_code, cleanup_expired_codes
from utils.paraphrase import paraphrase_text
from utils.ai_content import generate_document_content, summarise_text

app = Flask(__name__)
_BASE_DIR = Path(__file__).resolve().parent
app.config['SECRET_KEY'] = os.environ.get('SESSION_SECRET', 'dev-secret-key-change-in-production')
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024 * 1024
app.config['UPLOAD_FOLDER'] = str(_BASE_DIR / 'static' / 'uploads')
app.config['SHARED_FOLDER'] = str(_BASE_DIR / 'static' / 'shared')

# --- Always create required directories at module load (Gunicorn never runs __main__) ---
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['SHARED_FOLDER'], exist_ok=True)
os.makedirs(os.path.join(app.config['UPLOAD_FOLDER'], 'codes'), exist_ok=True)

ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx', 'ppt', 'pptx', 'txt'}
shared_links = {}


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def cleanup_old_files():
    upload_folder = Path(app.config['UPLOAD_FOLDER'])
    shared_folder = Path(app.config['SHARED_FOLDER'])
    current_time = time.time()

    for folder in [upload_folder, shared_folder]:
        if folder.exists():
            for file_path in folder.iterdir():
                if file_path.is_file() and file_path.name != '.gitkeep':
                    if current_time - file_path.stat().st_mtime > 3600:
                        try:
                            file_path.unlink()
                        except Exception:
                            pass


@app.route('/')
def index():
    cleanup_old_files()
    return render_template('index.html')


@app.route('/merge', methods=['GET', 'POST'])
def merge_pdfs():
    if request.method == 'POST':
        try:
            files = request.files.getlist('files')
            if len(files) < 2:
                return jsonify({'error': 'Please upload at least 2 PDF files'}), 400

            pdf_writer = PdfWriter()

            for file in files:
                if file and file.filename and allowed_file(file.filename):
                    pdf_reader = PdfReader(file.stream)
                    for page in pdf_reader.pages:
                        pdf_writer.add_page(page)

            output_filename = f'merged_{int(time.time())}.pdf'
            output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

            with open(output_path, 'wb') as output_file:
                pdf_writer.write(output_file)

            return jsonify({
                'success': True,
                'download_url': url_for('download_file', filename=output_filename)
            })
        except Exception as e:
            logger.warning("merge_pdfs failed: %s", e, exc_info=True)
            return jsonify({'error': str(e)}), 500

    return render_template('merge.html')


@app.route('/split', methods=['GET', 'POST'])
def split_pdf():
    if request.method == 'POST':
        try:
            file = request.files.get('file')
            page_ranges = request.form.get('pages', '')

            if not file or not file.filename or not allowed_file(file.filename):
                return jsonify({'error': 'Please upload a valid PDF file'}), 400

            pdf_reader = PdfReader(file.stream)
            total_pages = len(pdf_reader.pages)

            if not page_ranges:
                page_ranges = f'1-{total_pages}'

            pdf_writer = PdfWriter()

            for page_range in page_ranges.split(','):
                page_range = page_range.strip()
                if '-' in page_range:
                    start, end = map(int, page_range.split('-'))
                    for i in range(start - 1, min(end, total_pages)):
                        pdf_writer.add_page(pdf_reader.pages[i])
                else:
                    page_num = int(page_range)
                    if 1 <= page_num <= total_pages:
                        pdf_writer.add_page(pdf_reader.pages[page_num - 1])

            output_filename = f'split_{int(time.time())}.pdf'
            output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

            with open(output_path, 'wb') as output_file:
                pdf_writer.write(output_file)

            return jsonify({
                'success': True,
                'download_url': url_for('download_file', filename=output_filename),
                'total_pages': total_pages
            })
        except Exception as e:
            logger.warning("split_pdf failed: %s", e, exc_info=True)
            return jsonify({'error': str(e)}), 500

    return render_template('split.html')


@app.route('/convert', methods=['GET', 'POST'])
def convert_file():
    if request.method == 'POST':
        temp_input = None
        try:
            file = request.files.get('file')
            convert_to = request.form.get('convert_to', 'pdf')

            if not file or not file.filename:
                return jsonify({'error': 'Please upload a file'}), 400

            filename = secure_filename(file.filename)
            if '.' not in filename:
                return jsonify({'error': 'Invalid file name'}), 400

            file_ext = filename.rsplit('.', 1)[1].lower()
            temp_input = os.path.join(app.config['UPLOAD_FOLDER'], f'temp_{int(time.time())}.{file_ext}')
            file.save(temp_input)

            output_filename = f'converted_{int(time.time())}.{convert_to}'
            output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

            if file_ext == 'pdf' and convert_to == 'docx':
                converted = False
                if _PDF2DOCX_AVAILABLE:
                    try:
                        cv = PDF2DOCXConverter(temp_input)
                        cv.convert(output_path, start=0)
                        cv.close()
                        converted = True
                    except Exception as conv_error:
                        logger.warning("pdf2docx conversion failed, using fallback: %s", conv_error)

                if not converted:
                    try:
                        pdf_reader = PdfReader(temp_input)
                        doc = Document()
                        doc.add_heading('Converted from PDF', 0)
                        for i, page in enumerate(pdf_reader.pages, 1):
                            extracted_text = page.extract_text()
                            if extracted_text and extracted_text.strip():
                                doc.add_heading(f'Page {i}', level=1)
                                for paragraph in extracted_text.split('\n\n'):
                                    if paragraph.strip():
                                        doc.add_paragraph(paragraph.strip())
                            else:
                                doc.add_heading(f'Page {i}', level=1)
                                doc.add_paragraph('[No extractable text on this page]')
                        doc.save(output_path)
                    except Exception as fallback_error:
                        logger.warning("PDF->DOCX fallback failed: %s", fallback_error)
                        if temp_input and os.path.exists(temp_input):
                            os.remove(temp_input)
                        return jsonify({'error': 'PDF to DOCX conversion failed. Try converting to TXT format instead.'}), 500

            elif file_ext == 'pdf' and convert_to == 'txt':
                pdf_reader = PdfReader(temp_input)
                text_content = []
                for page in pdf_reader.pages:
                    extracted_text = page.extract_text()
                    if extracted_text:
                        text_content.append(extracted_text)
                    else:
                        text_content.append('[No extractable text on this page]')
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write('\n\n'.join(text_content))

            elif file_ext == 'docx' and convert_to == 'pdf':
                doc = Document(temp_input)
                can = canvas.Canvas(output_path, pagesize=letter)
                y_position = 750
                for para in doc.paragraphs:
                    text = para.text
                    if text.strip():
                        lines = text.split('\n')
                        for line in lines:
                            if line.strip():
                                can.drawString(50, y_position, line[:90])
                                y_position -= 15
                                if y_position < 50:
                                    can.showPage()
                                    y_position = 750
                can.save()

            elif file_ext == 'txt' and convert_to == 'pdf':
                with open(temp_input, 'r', encoding='utf-8') as f:
                    text_content = f.read()
                can = canvas.Canvas(output_path, pagesize=letter)
                y_position = 750
                lines = text_content.split('\n')
                for line in lines:
                    if y_position < 50:
                        can.showPage()
                        y_position = 750
                    can.drawString(50, y_position, line[:90])
                    y_position -= 15
                can.save()

            elif file_ext == 'docx' and convert_to == 'txt':
                doc = Document(temp_input)
                text_content = []
                for para in doc.paragraphs:
                    text_content.append(para.text)
                with open(output_path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(text_content))

            elif file_ext == 'txt' and convert_to == 'docx':
                with open(temp_input, 'r', encoding='utf-8') as f:
                    text_content = f.read()
                doc = Document()
                for line in text_content.split('\n'):
                    doc.add_paragraph(line)
                doc.save(output_path)

            else:
                if temp_input and os.path.exists(temp_input):
                    os.remove(temp_input)
                return jsonify({'error': f'Conversion from {file_ext.upper()} to {convert_to.upper()} is not supported'}), 400

            if temp_input and os.path.exists(temp_input):
                os.remove(temp_input)

            return jsonify({
                'success': True,
                'download_url': url_for('download_file', filename=output_filename)
            })
        except Exception as e:
            logger.warning("convert_file failed: %s", e, exc_info=True)
            if temp_input and os.path.exists(temp_input):
                try:
                    os.remove(temp_input)
                except Exception:
                    pass
            return jsonify({'error': str(e)}), 500

    return render_template('convert.html')


@app.route('/compress', methods=['GET', 'POST'])
def compress_pdf():
    if request.method == 'POST':
        try:
            file = request.files.get('file')

            if not file or not file.filename or not allowed_file(file.filename):
                return jsonify({'error': 'Please upload a valid PDF file'}), 400

            # Read file data into memory first to get original size accurately
            file_data = file.read()
            original_size = len(file_data)

            pdf_reader = PdfReader(io.BytesIO(file_data))
            pdf_writer = PdfWriter()

            for page in pdf_reader.pages:
                page.compress_content_streams()
                pdf_writer.add_page(page)

            output_filename = f'compressed_{int(time.time())}.pdf'
            output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

            with open(output_path, 'wb') as output_file:
                pdf_writer.write(output_file)

            compressed_size = os.path.getsize(output_path)
            reduction = ((original_size - compressed_size) / original_size * 100) if original_size > 0 else 0

            return jsonify({
                'success': True,
                'download_url': url_for('download_file', filename=output_filename),
                'original_size': original_size,
                'compressed_size': compressed_size,
                'reduction': round(reduction, 2)
            })
        except Exception as e:
            logger.warning("compress_pdf failed: %s", e, exc_info=True)
            return jsonify({'error': str(e)}), 500

    return render_template('compress.html')


@app.route('/rotate', methods=['GET', 'POST'])
def rotate_pdf():
    if request.method == 'POST':
        try:
            file = request.files.get('file')
            rotation = int(request.form.get('rotation', 90))

            if not file or not file.filename or not allowed_file(file.filename):
                return jsonify({'error': 'Please upload a valid PDF file'}), 400

            pdf_reader = PdfReader(file.stream)
            pdf_writer = PdfWriter()

            for page in pdf_reader.pages:
                page.rotate(rotation)
                pdf_writer.add_page(page)

            output_filename = f'rotated_{int(time.time())}.pdf'
            output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

            with open(output_path, 'wb') as output_file:
                pdf_writer.write(output_file)

            return jsonify({
                'success': True,
                'download_url': url_for('download_file', filename=output_filename)
            })
        except Exception as e:
            logger.warning("rotate_pdf failed: %s", e, exc_info=True)
            return jsonify({'error': str(e)}), 500

    return render_template('rotate.html')


@app.route('/secure', methods=['GET', 'POST'])
def secure_pdf():
    if request.method == 'POST':
        try:
            file = request.files.get('file')
            password = request.form.get('password', '')

            if not file or not file.filename or not allowed_file(file.filename):
                return jsonify({'error': 'Please upload a valid PDF file'}), 400

            if not password:
                return jsonify({'error': 'Please provide a password'}), 400

            pdf_reader = PdfReader(file.stream)
            pdf_writer = PdfWriter()

            for page in pdf_reader.pages:
                pdf_writer.add_page(page)

            pdf_writer.encrypt(password)

            output_filename = f'secured_{int(time.time())}.pdf'
            output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

            with open(output_path, 'wb') as output_file:
                pdf_writer.write(output_file)

            return jsonify({
                'success': True,
                'download_url': url_for('download_file', filename=output_filename)
            })
        except Exception as e:
            logger.warning("secure_pdf failed: %s", e, exc_info=True)
            return jsonify({'error': str(e)}), 500

    return render_template('secure.html')


def _sanitize_text_for_pdf(text):
    """Replace Unicode bullets/symbols so Helvetica renders them (avoids black squares)."""
    if not text:
        return text
    replacements = (
        ('\u2022', '- '),
        ('\u25CF', '- '),
        ('\u25E6', '- '),
        ('\u2043', '- '),
        ('\u2219', '- '),
        ('\u2023', '- '),
        ('\u00B7', '- '),
        ('\u2013', '-'),
        ('\u2014', '-'),
        ('\u2018', "'"),
        ('\u2019', "'"),
        ('\u201C', '"'),
        ('\u201D', '"'),
    )
    result = text
    for old, new in replacements:
        result = result.replace(old, new)
    return result


def generate_pdf_from_text(text, output_path):
    """Helper to generate a clean PDF from text using ReportLab."""
    text = _sanitize_text_for_pdf(text or '')
    can = canvas.Canvas(output_path, pagesize=letter)
    width, height = letter
    y_position = height - 50
    can.setFont("Helvetica", 10)

    lines = text.split('\n')
    for line in lines:
        while len(line) > 90:
            if y_position < 50:
                can.showPage()
                y_position = height - 50
            can.drawString(50, y_position, line[:90])
            line = line[90:]
            y_position -= 15

        if y_position < 50:
            can.showPage()
            y_position = height - 50
        can.drawString(50, y_position, line)
        y_position -= 15

    can.save()


def detect_scanned_pdf(file_path):
    """Detect if a PDF is likely scanned (little to no extractable text)."""
    try:
        reader = PdfReader(file_path)
        text_content = ""
        for i in range(min(len(reader.pages), 5)):
            text_content += reader.pages[i].extract_text() or ""
        return len(text_content.strip()) < 50
    except Exception:
        return True


def extract_text_from_pdf(file_path):
    """Extract text from a text-based PDF."""
    reader = PdfReader(file_path)
    text = ""
    for page in reader.pages:
        text += (page.extract_text() or "") + "\n"
    return text


def perform_ocr(file_path):
    """Perform OCR on a scanned PDF. Returns empty string if OCR is unavailable."""
    if not _OCR_AVAILABLE:
        logger.warning("OCR requested but pytesseract/pdf2image are not available.")
        return ""
    try:
        images = _convert_from_path(file_path)
        text = ""
        for image in images:
            text += _pytesseract.image_to_string(image) + "\n"
        return text
    except Exception as e:
        logger.warning("OCR error: %s", e)
        return ""


@app.route('/ai-pdf-generator', methods=['GET', 'POST'])
def ai_pdf_generator():
    if request.method == 'POST':
        try:
            content = request.form.get('content', '')
            if not content:
                return jsonify({'error': 'No content provided'}), 400

            output_filename = f'ai_gen_{int(time.time())}.pdf'
            output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

            generate_pdf_from_text(content, output_path)

            return jsonify({
                'success': True,
                'download_url': url_for('download_file', filename=output_filename)
            })
        except Exception as e:
            logger.warning("ai_pdf_generator failed: %s", e, exc_info=True)
            return jsonify({'error': str(e)}), 500
    return render_template('ai_generator.html')


@app.route('/api/ai-generate', methods=['POST'])
def api_ai_generate():
    """Generate document content from prompt via AI, then create PDF. No redirect."""
    try:
        data = request.get_json(silent=True) or {}
        prompt = (request.form.get('prompt') or data.get('prompt') or '').strip()
        if not prompt:
            return jsonify({'status': 'error', 'message': 'Please enter a topic or prompt.'}), 200
        success, result = generate_document_content(prompt)
        if not success:
            return jsonify({'status': 'error', 'message': result}), 200
        output_filename = f'ai_gen_{int(time.time())}.pdf'
        output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)
        generate_pdf_from_text(result, output_path)
        return jsonify({
            'status': 'success',
            'data': {
                'download_url': url_for('download_file', filename=output_filename),
                'content': result
            }
        })
    except Exception as e:
        logger.warning("api_ai_generate failed: %s", e, exc_info=True)
        return jsonify({'status': 'error', 'message': 'Temporary processing issue. Please try again.'}), 200


@app.route('/ai-pdf-summariser', methods=['GET', 'POST'])
def ai_pdf_summariser():
    if request.method == 'POST':
        file_path = None
        try:
            file = request.files.get('file')
            if not file or not file.filename:
                return jsonify({'error': 'No file uploaded'}), 400

            filename = secure_filename(file.filename)
            file_path = os.path.join(app.config['UPLOAD_FOLDER'], f'sum_{int(time.time())}_{filename}')
            file.save(file_path)

            is_scanned = detect_scanned_pdf(file_path)

            if is_scanned:
                if not _OCR_AVAILABLE:
                    # OCR unavailable — fall back to text extraction and warn user
                    text = extract_text_from_pdf(file_path)
                    if not text.strip():
                        if os.path.exists(file_path):
                            os.remove(file_path)
                        return jsonify({'error': 'This appears to be a scanned PDF and OCR is not available on this server. Please upload a text-based PDF.'}), 400
                    is_scanned = False
                else:
                    text = perform_ocr(file_path)
                    if not text.strip():
                        if os.path.exists(file_path):
                            os.remove(file_path)
                        return jsonify({'error': 'OCR failed to extract text. The document might be unreadable.'}), 500
            else:
                text = extract_text_from_pdf(file_path)

            if os.path.exists(file_path):
                os.remove(file_path)

            return jsonify({
                'success': True,
                'text': text,
                'is_scanned': is_scanned
            })
        except Exception as e:
            logger.warning("ai_pdf_summariser failed: %s", e, exc_info=True)
            if file_path and os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except Exception:
                    pass
            return jsonify({'error': str(e)}), 500
    return render_template('ai_summariser.html')


@app.route('/api/summarise', methods=['POST'])
def api_summarise():
    """Summarise text via AI. No redirect."""
    try:
        data = request.get_json(silent=True) or {}
        text = (request.form.get('text') or data.get('text') or '').strip()
        summary_type = (request.form.get('type') or data.get('type') or 'short').strip().lower()
        if not text:
            return jsonify({'status': 'error', 'message': 'No text to summarise.'}), 200
        success, result = summarise_text(text, summary_type)
        if not success:
            return jsonify({'status': 'error', 'message': result}), 200
        return jsonify({'status': 'success', 'data': result})
    except Exception as e:
        logger.warning("api_summarise failed: %s", e, exc_info=True)
        return jsonify({'status': 'error', 'message': 'Temporary processing issue. Please try again.'}), 200


@app.route('/ai-pdf-summariser/export', methods=['POST'])
def export_summary():
    try:
        content = request.form.get('content', '')
        fmt = request.form.get('format', 'pdf')

        if not content:
            return jsonify({'error': 'No content provided'}), 400

        output_filename = f'summary_{int(time.time())}.{fmt}'
        output_path = os.path.join(app.config['UPLOAD_FOLDER'], output_filename)

        if fmt == 'pdf':
            generate_pdf_from_text(content, output_path)
        else:
            with open(output_path, 'w', encoding='utf-8') as f:
                f.write(content)

        return jsonify({
            'success': True,
            'download_url': url_for('download_file', filename=output_filename)
        })
    except Exception as e:
        logger.warning("export_summary failed: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500


@app.route('/share', methods=['GET', 'POST'])
def share():
    if request.method == 'POST':
        try:
            share_type = request.form.get('share_type', 'file')

            if share_type == 'file':
                cleanup_expired_codes()
                file = request.files.get('file')
                if not file or not file.filename:
                    return jsonify({'error': 'Please upload a file'}), 400

                filename = secure_filename(file.filename)

                # 1. Create link (24 hours)
                unique_id = secrets.token_urlsafe(16)
                file_path_link = os.path.join(app.config['SHARED_FOLDER'], f'{unique_id}_{filename}')
                file.save(file_path_link)

                share_link = url_for('get_shared', share_id=unique_id, _external=True)
                expiry = datetime.now() + timedelta(hours=24)

                shared_links[unique_id] = {
                    'type': 'file',
                    'path': file_path_link,
                    'filename': filename,
                    'expiry': expiry
                }

                # 2. Create access code (15 minutes)
                code = generate_code(6)
                codes_base = os.path.join(app.config['UPLOAD_FOLDER'], 'codes')
                code_dir = os.path.join(codes_base, code.upper())
                os.makedirs(code_dir, exist_ok=True)

                file_path_code = os.path.join(code_dir, filename)
                os.makedirs(os.path.dirname(file_path_code), exist_ok=True)
                shutil.copy2(file_path_link, file_path_code)

                file_path_code_abs = os.path.normpath(os.path.abspath(file_path_code))
                register_file(code, file_path_code_abs, filename)

                return jsonify({
                    'success': True,
                    'share_link': share_link,
                    'code': code,
                    'expiry': expiry.strftime('%Y-%m-%d %H:%M:%S'),
                    'filename': filename
                })
            else:
                cleanup_expired_codes()
                text_content = request.form.get('text_content', '')
                if not text_content:
                    return jsonify({'error': 'Please provide text content'}), 400

                # 1. Create link (24 hours)
                unique_id = secrets.token_urlsafe(16)
                expiry = datetime.now() + timedelta(hours=24)

                shared_links[unique_id] = {
                    'type': 'text',
                    'content': text_content,
                    'expiry': expiry
                }

                share_link = url_for('get_shared', share_id=unique_id, _external=True)

                # 2. Create access code (15 minutes)
                code = generate_code(6)
                register_text(code, text_content)

                return jsonify({
                    'success': True,
                    'share_link': share_link,
                    'code': code,
                    'expiry': expiry.strftime('%Y-%m-%d %H:%M:%S')
                })
        except Exception as e:
            logger.warning("share failed: %s", e, exc_info=True)
            return jsonify({'error': str(e)}), 500

    cleanup_expired_codes()
    return render_template('share.html')


@app.route('/shared/<share_id>')
def get_shared(share_id):
    if share_id not in shared_links:
        return 'Link not found or expired', 404

    shared = shared_links[share_id]

    if datetime.now() > shared['expiry']:
        del shared_links[share_id]
        return 'Link expired', 410

    if shared['type'] == 'file':
        return send_file(shared['path'], as_attachment=True, download_name=shared['filename'])
    else:
        return render_template('shared_text.html', content=shared['content'])


@app.route('/download/<filename>')
def download_file(filename):
    # Prevent path traversal
    if filename != os.path.basename(filename):
        return 'File not found', 404
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file_path = os.path.normpath(os.path.abspath(file_path))
    if not file_path.startswith(os.path.abspath(app.config['UPLOAD_FOLDER'])):
        return 'File not found', 404
    if os.path.exists(file_path) and os.path.isfile(file_path):
        return send_file(file_path, as_attachment=True, download_name=filename)
    return 'File not found', 404


@app.route('/paraphrase')
def paraphrase_page():
    """AI Paraphrasing Tool - rewrite text in different tones."""
    return render_template('paraphrase.html')


@app.route('/api/paraphrase', methods=['POST'])
def api_paraphrase():
    """API endpoint for AI paraphrasing. Accepts text and tone, returns paraphrased result."""
    try:
        data = request.get_json(silent=True) or {}
        text = (request.form.get('text') or data.get('text') or '').strip()
        tone = (request.form.get('tone') or data.get('tone') or 'standard').strip()
        if not text:
            return jsonify({'status': 'error', 'message': 'Please enter some text to paraphrase.'}), 200
        success, result = paraphrase_text(text, tone)
        if success:
            return jsonify({'status': 'success', 'data': result})
        return jsonify({'status': 'error', 'message': result}), 200
    except Exception as e:
        logger.warning("api_paraphrase failed: %s", e, exc_info=True)
        return jsonify({'status': 'error', 'message': 'Temporary processing issue. Please try again.'}), 200


@app.route('/api/receive', methods=['POST'])
def api_receive():
    """Receive file or text by access code."""
    try:
        cleanup_expired_codes()

        code = request.form.get('code', '').strip()
        if not code:
            return jsonify({'error': 'Please enter an access code'}), 400

        info = get_file_info(code)

        if not info:
            return jsonify({'error': 'Invalid or expired access code'}), 404

        info_type = info.get('type', 'file')

        if info_type == 'text':
            content = info.get('content', '')
            if not content:
                return jsonify({'error': 'Text content not found'}), 404

            delete_code(code)

            return jsonify({
                'success': True,
                'type': 'text',
                'content': content
            })
        else:
            file_path = info.get('file_path')
            filename = info.get('filename')

            if not file_path:
                return jsonify({'error': 'File path not found'}), 404

            file_path = os.path.normpath(os.path.abspath(file_path))

            if not os.path.exists(file_path):
                delete_code(code)
                return jsonify({'error': 'File not found or already retrieved'}), 404

            try:
                with open(file_path, 'rb') as f:
                    file_data = f.read()

                delete_code(code)

                file_stream = io.BytesIO(file_data)
                file_stream.seek(0)

                return send_file(file_stream, as_attachment=True, download_name=filename, mimetype='application/octet-stream')
            except IOError as e:
                delete_code(code)
                return jsonify({'error': f'Error reading file: {str(e)}'}), 500
    except Exception as e:
        logger.warning("api_receive failed: %s", e, exc_info=True)
        return jsonify({'error': str(e)}), 500


# Entry point for local development only.
# Gunicorn does NOT run this block — directories are created at module level above.
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
