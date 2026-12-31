#!/bin/bash

set -e

echo "Installing project dependencies..."

pip install -r requirements.txt

echo "Collecting Django static files..."

python manage.py collectstatic --noinput

echo "Static files collection completed."

echo "Checking Django admin CSS..."

test -f staticfiles_build/static/admin/css/base.css

echo "Django admin CSS successfully collected."