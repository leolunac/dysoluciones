"""Almacenamiento y límite de las fotos opcionales de técnicos."""
from pathlib import PurePosixPath
from uuid import uuid4
from django.core.exceptions import ValidationError


def ruta_foto_tecnico(instance, filename):
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
    return f"tecnicos/perfiles/{uuid4().hex}{extension}"


def validar_tamano_foto_tecnico(archivo):
    if archivo.size > 2 * 1024 * 1024:
        raise ValidationError("La foto no debe superar 2 MB.")
