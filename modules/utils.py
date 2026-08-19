from flask import current_app
import qrcode
from io import BytesIO
import base64
import uuid
from PIL import Image
import os

def allowed_file(filename, allowed_extensions):
    """检查文件后缀名是否合法"""
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in allowed_extensions

def generate_qrcode_base64(data, logo_path=None):
    """生成二维码并转为base64字符串，可选嵌入logo"""
    qr = qrcode.QRCode(version=3, box_size=10, border=3, error_correction=qrcode.constants.ERROR_CORRECT_H)
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert('RGB')
    
    # 嵌入logo
    if logo_path and os.path.exists(logo_path):
        try:
            logo = Image.open(logo_path).convert('RGBA')
            # 计算logo大小（二维码的20%）
            qr_width, qr_height = img.size
            logo_size = qr_width // 5
            logo = logo.resize((logo_size, logo_size), Image.LANCZOS)
            
            # 创建圆角蒙版
            mask = Image.new('RGBA', (logo_size, logo_size), (0, 0, 0, 0))
            from PIL import ImageDraw
            draw = ImageDraw.Draw(mask)
            draw.ellipse((0, 0, logo_size, logo_size), fill=(255, 255, 255, 255))
            logo = Image.composite(logo, Image.new('RGBA', logo.size, (0,0,0,0)), mask)
            
            # 计算居中位置
            pos = ((qr_width - logo_size) // 2, (qr_height - logo_size) // 2)
            img.paste(logo, pos, logo)
        except Exception as e:
            current_app.logger.error(f"嵌入logo失败: {e}")
    
    buffered = BytesIO()
    img.save(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode()
    return f"data:image/png;base64,{img_str}"

def generate_filename(prefix, extension):
    """生成唯一文件名"""
    return f"{prefix}_{uuid.uuid4().hex}.{extension}"