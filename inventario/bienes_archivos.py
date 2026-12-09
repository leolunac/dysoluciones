import uuid
from pathlib import Path
from django.core.exceptions import ValidationError


def ruta_factura_bien(instancia, nombre):
    return f"bienes/facturas/{uuid.uuid4().hex}{Path(nombre).suffix.lower()}"


def validar_factura_bien(archivo):
    if not archivo:
        return
    if archivo.size > 10 * 1024 * 1024:
        raise ValidationError("El soporte no puede superar 10 MB.")
    extension = Path(archivo.name).suffix.lower()
    if extension not in {".pdf", ".jpg", ".jpeg", ".png"}:
        raise ValidationError("Adjunte únicamente PDF, JPG o PNG.")
    estaba_cerrado = getattr(archivo, "closed", False)
    posicion = archivo.tell()
    try:
        archivo.seek(0)
        if extension == ".pdf":
            if archivo.read(5) != b"%PDF-":
                raise ValidationError("El soporte no es un PDF válido.")
        else:
            from PIL import Image
            try:
                imagen = Image.open(archivo)
                esperado = "PNG" if extension == ".png" else "JPEG"
                if imagen.format != esperado:
                    raise ValueError("Formato incorrecto")
                imagen.verify()
            except Exception as exc:
                raise ValidationError("La imagen del soporte no es válida.") from exc
    finally:
        archivo.seek(posicion)
        if estaba_cerrado:
            archivo.close()
