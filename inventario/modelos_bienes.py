from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Lower, Trim
from gestion_humana.storage import almacenamiento_privado
from .bienes_archivos import ruta_factura_bien, validar_factura_bien


class BienInventariable(models.Model):
    CATEGORIAS = [("HERRAMIENTA", "Herramienta"), ("OFICINA", "Equipo de oficina")]
    ESTADOS = [("DISPONIBLE", "Disponible"), ("ASIGNADO", "Asignado"),
               ("REPARACION", "En reparación"), ("BAJA", "Dado de baja")]
    categoria = models.CharField(max_length=20, choices=CATEGORIAS)
    nombre = models.CharField(max_length=200)
    marca = models.CharField(max_length=120, blank=True)
    modelo = models.CharField(max_length=120, blank=True)
    serial = models.CharField(max_length=120, blank=True,
        help_text="Deje vacío si no tiene serial; cada bien tendrá su código propio.")
    fecha_adquisicion = models.DateField(null=True, blank=True)
    valor_adquisicion = models.DecimalField(max_digits=16, decimal_places=2, null=True,
        blank=True, validators=[MinValueValidator(Decimal("0"))],
        help_text="Valor de adquisición en COP. Deje vacío si aún debe verificarlo.")
    referencia_factura = models.CharField(max_length=120, blank=True)
    factura = models.FileField(storage=almacenamiento_privado, upload_to=ruta_factura_bien,
        validators=[validar_factura_bien], null=True, blank=True,
        help_text="Soporte privado: PDF, JPG o PNG; máximo 10 MB.")
    estado = models.CharField(max_length=20, choices=ESTADOS, default="DISPONIBLE", editable=False)
    responsable = models.ForeignKey("gestion_humana.Empleado", on_delete=models.PROTECT,
        null=True, blank=True, editable=False, related_name="bienes_asignados")
    ubicacion = models.CharField(max_length=200, default="Bodega")
    observaciones = models.TextField(blank=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="bienes_creados")
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="bienes_actualizados")
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["nombre", "pk"]
        constraints = [
            models.UniqueConstraint(Lower(Trim("serial")), condition=~models.Q(serial=""),
                name="bien_serial_no_vacio_unico"),
            models.CheckConstraint(condition=models.Q(valor_adquisicion__gte=0) | models.Q(valor_adquisicion__isnull=True),
                name="bien_valor_no_negativo"),
            models.CheckConstraint(condition=(models.Q(estado="ASIGNADO", responsable__isnull=False)
                | (~models.Q(estado="ASIGNADO") & models.Q(responsable__isnull=True))),
                name="bien_responsable_segun_estado"),
        ]

    @property
    def codigo(self):
        return f"BIEN-{self.pk:06d}" if self.pk else "Se asigna al guardar"

    def clean(self):
        super().clean()
        self.serial = self.serial.strip()
        self.nombre = self.nombre.strip()
        if not self.nombre:
            raise ValidationError({"nombre": "Indique el nombre del bien."})

    def __str__(self):
        return f"{self.codigo} · {self.nombre}"


class ActaBien(models.Model):
    TIPOS = [("ALTA", "Registro de bien"), ("ACTUALIZACION", "Actualización de datos"),
             ("ENTREGA", "Entrega al trabajador"), ("DEVOLUCION", "Recepción de devolución"),
             ("ESTADO", "Cambio de estado / ubicación")]
    tipo = models.CharField(max_length=20, choices=TIPOS)
    solicitud = models.UUIDField(unique=True)
    huella = models.CharField(max_length=64)
    empleado = models.ForeignKey("gestion_humana.Empleado", on_delete=models.PROTECT,
        null=True, blank=True, related_name="actas_bienes")
    empleado_nombre = models.CharField(max_length=250, blank=True)
    observaciones = models.TextField(blank=True)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="actas_bienes_registradas")
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado", "-pk"]

    @property
    def numero(self):
        return f"ACT-{self.pk:06d}"


class MovimientoBien(models.Model):
    acta = models.ForeignKey(ActaBien, on_delete=models.PROTECT, related_name="movimientos")
    bien = models.ForeignKey(BienInventariable, on_delete=models.PROTECT, related_name="historial")
    anterior = models.JSONField(default=dict)
    nuevo = models.JSONField(default=dict)

    class Meta:
        ordering = ["-acta__creado", "-pk"]
        constraints = [models.UniqueConstraint(fields=["acta", "bien"], name="bien_unico_por_acta")]
