from io import BytesIO
from pathlib import PurePosixPath
from django import forms
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from PIL import Image
from .models import Tecnico
from .fotos_tecnicos import ruta_foto_tecnico, validar_tamano_foto_tecnico


class FotoTecnicoForm(forms.ModelForm):
    class Meta:
        model = Tecnico
        fields = ['foto']


class FotoTecnicoTests(SimpleTestCase):
    def test_iniciales_nombres_compuestos_y_vacios(self):
        for nombre, esperado in [('Andrés Villada', 'AV'), ('  José Luis Pérez  ', 'JP'),
                                  ('Andy', 'A'), ('', 'T')]:
            self.assertEqual(Tecnico(nombre=nombre).iniciales, esperado)

    def test_foto_opcional(self):
        self.assertTrue(FotoTecnicoForm(data={}).is_valid())
        self.assertFalse(Tecnico(nombre='Andy').foto)

    def test_acepta_imagen_real(self):
        salida = BytesIO()
        Image.new('RGB', (8, 8)).save(salida, format='PNG')
        foto = SimpleUploadedFile('foto.png', salida.getvalue(), content_type='image/png')
        form = FotoTecnicoForm(data={}, files={'foto': foto})
        self.assertTrue(form.is_valid(), form.errors)

    def test_rechaza_texto_disfrazado_de_imagen(self):
        foto = SimpleUploadedFile('foto.jpg', b'no es una imagen', content_type='image/jpeg')
        self.assertFalse(FotoTecnicoForm(data={}, files={'foto': foto}).is_valid())

    def test_rechaza_extension_no_admitida(self):
        salida = BytesIO()
        Image.new('RGB', (8, 8)).save(salida, format='GIF')
        foto = SimpleUploadedFile('foto.gif', salida.getvalue(), content_type='image/gif')
        self.assertFalse(FotoTecnicoForm(data={}, files={'foto': foto}).is_valid())

    def test_limite_dos_mb(self):
        archivo = SimpleUploadedFile('foto.jpg', b'x' * (2 * 1024 * 1024))
        validar_tamano_foto_tecnico(archivo)
        archivo.size += 1
        with self.assertRaises(ValidationError):
            validar_tamano_foto_tecnico(archivo)

    def test_ruta_aleatoria_sin_nombre_original(self):
        tecnico = Tecnico(nombre='Andy')
        una = ruta_foto_tecnico(tecnico, '../../nombre privado.JPG')
        otra = ruta_foto_tecnico(tecnico, r'C:\privado\nombre privado.JPG')
        self.assertNotEqual(una, otra)
        for ruta in [una, otra]:
            self.assertEqual(PurePosixPath(ruta).parent.as_posix(), 'tecnicos/perfiles')
            self.assertRegex(PurePosixPath(ruta).name, r'^[0-9a-f]{32}\.jpg$')
