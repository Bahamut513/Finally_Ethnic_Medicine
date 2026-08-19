"""Gunicorn WSGI 入口 — 生产部署用"""
from app import app

if __name__ == '__main__':
    app.run()
