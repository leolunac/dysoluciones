from django.core.validators import FileExtensionValidator
from django.db import migrations, models
import operacion.fotos_tecnicos


class Migration(migrations.Migration):
    dependencies = [("operacion", "0041_emergencia_es_prueba")]
    operations = [migrations.AddField(
        model_name="tecnico", name="foto",
        field=models.ImageField(
            "Foto de perfil", upload_to=operacion.fotos_tecnicos.ruta_foto_tecnico,
            blank=True,
            validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]),
                        operacion.fotos_tecnicos.validar_tamano_foto_tecnico],
            help_text="Opcional. JPG, PNG o WebP, máximo 2 MB. Se muestra en el panel del técnico.",
        ),
    )]
