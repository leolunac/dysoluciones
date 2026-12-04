"""Vista previa por defecto; archiva únicamente los IDs revisados y confirmados."""
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from operacion.archivo_actividades import preparar_archivo_actividades, aplicar_archivo_actividades


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--ids", type=int, nargs="+", required=True)
        parser.add_argument("--usuario", required=True)
        parser.add_argument("--aplicar", action="store_true")
        parser.add_argument("--confirmar", default="")

    def handle(self, *args, **options):
        User = get_user_model()
        try:
            usuario = User.objects.get(**{User.USERNAME_FIELD: options["usuario"]})
        except User.DoesNotExist as exc:
            raise CommandError("No existe el usuario indicado.") from exc
        try:
            registros, huella = preparar_archivo_actividades(options["ids"], usuario)
            for registro in registros:
                estado = "YA ARCHIVADA" if registro["archivada_prueba_en"] else "ARCHIVAR"
                self.stdout.write(
                    f"{estado} | ID {registro['id']} | {registro['fecha']} | "
                    f"Técnico {registro['tecnico_id']} | Cliente {registro['cliente_id']} | "
                    f"Caso {registro['servicio_id']} | Remisión {registro['remision_id']}"
                )
            self.stdout.write("HUELLA DE REVISION: " + huella)
            if not options["aplicar"]:
                self.stdout.write("Vista previa: no se modificó ningún dato.")
                return
            cantidad = aplicar_archivo_actividades(options["ids"], usuario, options["confirmar"])
        except (PermissionDenied, ValidationError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(f"Actividades archivadas: {cantidad}. Inventario sin modificaciones.")
