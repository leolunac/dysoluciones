"""Identidad y firma propia del revisor; cada informe conserva su copia."""
from io import BytesIO
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image,ImageOps,UnidentifiedImageError
from .modelos_informe_lavado import FirmaRevisor


def cargo_revisor(usuario):
    if usuario.groups.filter(name='GESTION_SUPERVISOR').exists():return 'Supervisor'
    if usuario.groups.filter(name='GESTION_COORDINADOR').exists():return 'Coordinador'
    return 'Administrador'


def firma_validada(archivo):
    if archivo.size>5*1024*1024:raise ValidationError('La firma debe pesar como máximo 5 MB.')
    try:
        im=Image.open(archivo)
        if im.format not in ['PNG','JPEG','WEBP'] or im.width*im.height>15000000:
            raise ValidationError('Use una imagen PNG, JPG o WEBP de hasta 15 megapíxeles.')
        im.load();im=ImageOps.exif_transpose(im).convert('RGBA');im.thumbnail((1400,600))
        salida=BytesIO();im.save(salida,format='PNG')
        return ContentFile(salida.getvalue(),name='firma.png')
    except (OSError,ValueError,UnidentifiedImageError,Image.DecompressionBombError) as exc:
        raise ValidationError('No se pudo leer la imagen de la firma.') from exc


def capturar_firma(informe,usuario):
    perfil=FirmaRevisor.objects.filter(usuario=usuario).first()
    informe.firma_nombre=perfil.nombre if perfil else (usuario.get_full_name().strip() or usuario.username)
    informe.firma_cargo=perfil.cargo if perfil else cargo_revisor(usuario)
    informe.firma_imagen=''
    if perfil and perfil.imagen:
        try:
            with perfil.imagen.open('rb') as archivo:
                informe.firma_imagen.save('firma.png',ContentFile(archivo.read()),save=False)
        except OSError as exc:
            raise ValidationError('No se encuentra la imagen de su firma. Cárguela nuevamente en Mi firma de revisión.') from exc
