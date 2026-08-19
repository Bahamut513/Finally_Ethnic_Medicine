from .models import *
from .database import get_db_connection
from .utils import allowed_file, generate_qrcode_base64
from .config import Config
from .environment import environment_bp
from .science import science_bp


