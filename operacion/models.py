import uuid
from django.db import models, router, transaction
from django.core.exceptions import ValidationError
from django.db.models.functions import Lower, Trim
from django.utils import timezone
from datetime import time
from decimal import Decimal
from django.conf import settings
from django.core.validators import FileExtensionValidator
from .fotos_tecnicos import ruta_foto_tecnico, validar_tamano_foto_tecnico

# =========================
# CLIENTE
# =========================

class Cliente(models.Model):

    TIPO_CONTRATO = [
        ('7X24', 'Contrato 7x24'),
        ('PREVENTIVO', 'Contrato Preventivo'),
        ('SIN_CONTRATO', 'Sin Contrato'),
    ]

    FRECUENCIA_LAVADO = [
        (None, 'Sin lavado periódico'),
        (4, 'Cada 4 meses'),
        (6, 'Cada 6 meses'),
    ]

    nombre = models.CharField(max_length=200)
    nit = models.CharField(max_length=30, unique=True, null=True, blank=True)
    direccion = models.CharField(max_length=250)
    telefono_porteria = models.CharField(max_length=50)
    administrador = models.CharField(max_length=200)
    email = models.EmailField()
    tipo_contrato = models.CharField(max_length=20, choices=TIPO_CONTRATO)
    frecuencia_lavado = models.IntegerField(
        choices=FRECUENCIA_LAVADO,
        null=True,
        blank=True,
        default=None,
        help_text="Seleccione 4 o 6 meses solo si la unidad tiene lavado periódico. "
                  "Sin lavado periódico permite registrar servicios ocasionales.",
    )
    fecha_ultimo_lavado = models.DateField(null=True, blank=True)
    activo = models.BooleanField(default=True)

    def __str__(self):
        return self.nombre

# =========================================
# CONTRATOS / PASES
# =========================================

class ContratoPase(models.Model):

    TIPO = [
        ("7X24", "Contrato 7x24"),
        ("PREVENTIVO", "Contrato preventivo"),
        ("OTRO", "Otro"),
    ]

    PERIODICIDAD = [
        ("MENSUAL", "Mensual"),
        ("BIMESTRAL", "Bimestral"),
        ("TRIMESTRAL", "Trimestral"),
        ("CUATRIMESTRAL", "Cada 4 meses"),
    ]

    ESTADO_VALOR = [
        ("PROVISIONAL", "Provisional"),
        ("DEFINITIVO", "Definitivo"),
        ("PENDIENTE_ACTUALIZACION", "Pendiente de actualizacion"),
    ]

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="contratos_pases",
    )

    numero_pase = models.CharField(
        max_length=30,
        unique=True,
    )

    nombre_servicio = models.CharField(
        max_length=250,
    )

    tipo = models.CharField(
        max_length=20,
        choices=TIPO,
        default="PREVENTIVO",
    )

    valor_cuota = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    periodicidad = models.CharField(
        max_length=20,
        choices=PERIODICIDAD,
    )

    estado_valor = models.CharField(
        max_length=30,
        choices=ESTADO_VALOR,
        default="DEFINITIVO",
    )

    direccion_servicio = models.CharField(
        max_length=250,
        blank=True,
    )

    observaciones = models.TextField(
        blank=True,
    )

    fecha_inicio_facturacion = models.DateField(
        null=True,
        blank=True,
    )

    dia_limite_facturacion = models.PositiveSmallIntegerField(
        default=15,
    )

    activo = models.BooleanField(
        default=True,
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["cliente__nombre", "numero_pase"]
        verbose_name = "Contrato o pase"
        verbose_name_plural = "Contratos o pases"

    def __str__(self):
        return f"{self.numero_pase} - {self.cliente.nombre}"


# =========================================
# PROGRAMACION Y CONTROL DE FACTURACION
# =========================================

class FacturacionPase(models.Model):

    ESTADO = [
        ("POR_CONFIRMAR", "Por confirmar en Siigo"),
        ("PENDIENTE", "Pendiente"),
        ("FACTURADA", "Facturada"),
        ("APLAZADA", "Aplazada"),
        ("NO_FACTURAR", "No facturar"),
    ]

    contrato = models.ForeignKey(
        ContratoPase,
        on_delete=models.PROTECT,
        related_name="facturaciones",
    )

    periodo = models.DateField(
        help_text="Primer dia del mes que corresponde facturar.",
    )

    fecha_limite = models.DateField()

    valor_programado = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    estado = models.CharField(
        max_length=25,
        choices=ESTADO,
        default="PENDIENTE",
    )

    numero_factura = models.CharField(
        max_length=50,
        blank=True,
    )

    fecha_factura = models.DateField(
        null=True,
        blank=True,
    )

    valor_facturado = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )

    observaciones = models.TextField(
        blank=True,
    )

    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="facturaciones_pases_registradas",
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["periodo", "contrato__cliente__nombre"]
        verbose_name = "Facturacion de pase"
        verbose_name_plural = "Facturaciones de pases"
        constraints = [
            models.UniqueConstraint(
                fields=["contrato", "periodo"],
                name="facturacion_unica_por_pase_periodo",
            ),
        ]
        indexes = [
            models.Index(fields=["periodo", "estado"]),
        ]

    def __str__(self):
        return (
            f"{self.contrato.numero_pase} - "
            f"{self.periodo:%Y-%m} - {self.get_estado_display()}"
        )


# =========================================
# ADMINISTRACIONES
# =========================================

class Administracion(models.Model):
    nombre = models.CharField(max_length=200)
    nit = models.CharField(max_length=30, blank=True)
    telefono = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "Administración"
        verbose_name_plural = "Administraciones"

    def __str__(self):
        return self.nombre


class AdministracionUnidad(models.Model):
    administracion = models.ForeignKey(
        Administracion,
        on_delete=models.PROTECT,
        related_name="unidades_asignadas",
    )

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="historial_administraciones",
    )

    fecha_inicio = models.DateField()

    fecha_fin = models.DateField(
        null=True,
        blank=True,
    )

    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["-activo", "-fecha_inicio"]
        verbose_name = "Administración de unidad"
        verbose_name_plural = "Administraciones de unidades"

    def __str__(self):
        return (
            f"{self.administracion.nombre} - "
            f"{self.cliente.nombre}"
        )
# =========================
# TECNICO
# =========================

class Tecnico(models.Model):
    user = models.OneToOneField(
    settings.AUTH_USER_MODEL,
    on_delete=models.SET_NULL,
    null=True,
    blank=True,
    related_name="perfil_tecnico",
    verbose_name="Usuario de acceso",
)

    nombre = models.CharField(max_length=200)
    foto = models.ImageField(
        "Foto de perfil", upload_to=ruta_foto_tecnico, blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"]),
                    validar_tamano_foto_tecnico],
        help_text="Opcional. JPG, PNG o WebP, máximo 2 MB. Se muestra en el panel del técnico.",
    )
    telefono = models.CharField(max_length=50)
    especialidad = models.CharField(max_length=200)
    valor_hora_diurna = models.DecimalField(max_digits=10, decimal_places=2)
    valor_hora_nocturna = models.DecimalField(max_digits=10, decimal_places=2)
    activo = models.BooleanField(default=True)

    @property
    def iniciales(self):
        partes = self.nombre.split()
        if not partes:
            return "T"
        return (partes[0][0] + (partes[-1][0] if len(partes) > 1 else "")).upper()

    def __str__(self):
        return self.nombre


# =========================
# EMERGENCIA
# =========================


# =========================
# EMERGENCIA / SERVICIO 7X24
# =========================

class SectorCliente(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name="sectores")
    nombre = models.CharField(max_length=80)

    class Meta:
        ordering = ("cliente__nombre", "nombre", "pk")
        verbose_name = "Sector del cliente"
        verbose_name_plural = "Sectores de clientes"
        constraints = [models.UniqueConstraint(Lower(Trim("nombre")), "cliente", name="sector_cliente_nombre_unico")]

    def clean(self):
        super().clean()
        self.nombre = self.nombre.strip()
        if not self.nombre:
            raise ValidationError({"nombre": "Escriba el nombre del sector."})
        if self.pk:
            previo = type(self).objects.filter(pk=self.pk).values("cliente_id", "nombre").first()
            if previo and (previo["cliente_id"] != self.cliente_id or previo["nombre"] != self.nombre):
                raise ValidationError("El cliente y el nombre de un sector guardado no se pueden cambiar; conservan la referencia histórica.")

    def __str__(self):
        return f"{self.cliente.nombre} — {self.nombre}"


def validar_sector_cliente(registro):
    if registro.sector_id:
        cliente_sector = SectorCliente.objects.filter(pk=registro.sector_id).values_list("cliente_id", flat=True).first()
        if cliente_sector is None or cliente_sector != registro.cliente_id:
            raise ValidationError({"sector": "Seleccione un sector del cliente de este registro."})


class Emergencia(models.Model):
    es_prueba = models.BooleanField(
        default=False, editable=False,
        help_text="Registro de prueba excluido de los indicadores de servicios del panel gerencial.",
    )
    guardia = models.ForeignKey(
        "TurnoGuardia", on_delete=models.PROTECT, null=True, blank=True,
        editable=False, related_name="servicios",
    )
    recibido_por_usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        editable=False, related_name="llamadas_guardia_recibidas",
    )
    solicitud_guardia = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    sector = models.ForeignKey(SectorCliente, on_delete=models.PROTECT, null=True, blank=True, related_name="servicios")

    def clean(self):
        super().clean()
        validar_sector_cliente(self)
        if self.pk and self.bitacoras.exclude(sector_id=None).exclude(sector_id=self.sector_id).exists():
            raise ValidationError({"sector": "Hay novedades relacionadas con otro sector. Revise sus vínculos antes de cambiar el sector del servicio."})


    ESTADO = [
        ('PENDIENTE', 'Pendiente'),
        ('EN_PROCESO', 'En Proceso'),
        ('ATENDIDA', 'Atendida'),
        ('CERRADA', 'Cerrada'),
    ]

    PRIORIDAD = [
        ('ALTA', 'Alta'),
        ('MEDIA', 'Media'),
        ('NORMAL', 'Normal'),
    ]

    TIPO_SERVICIO = [
        ("EMERGENCIA", "Emergencia"),
        ("CORRECTIVO", "Correctivo"),
        ("LAVADO", "Lavado de tanques"),
        ("GARANTIA", "Garantía"),
        ("REVISION", "Revisión"),
    ]

    RESULTADO_SERVICIO = [
        ("OPERATIVO", "Operativo"),
        ("OPERATIVO_PROVISIONAL", "Operativo provisional"),
        ("PENDIENTE_REPUESTO", "Pendiente repuesto"),
        ("REQUIERE_COTIZACION", "Requiere cotización"),
        ("REQUIERE_REGRESO", "Requiere regreso"),
        ("NO_SOLUCIONADO", "No solucionado"),
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE)
    tecnico = models.ForeignKey(
        Tecnico,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )

    numero_caso = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True
    )

    tipo_servicio = models.CharField(
        max_length=20,
        choices=TIPO_SERVICIO,
        default="CORRECTIVO"
    )

    persona_llama = models.CharField(max_length=150, null=True, blank=True)
    telefono_llama = models.CharField(max_length=50, null=True, blank=True)

    recibido_por = models.CharField(
        max_length=150,
        null=True,
        blank=True,
        help_text="Coordinador o técnico de turno que recibió la llamada"
    )

    fecha_llamada = models.DateTimeField(default=timezone.now)
    fecha_atencion = models.DateTimeField(null=True, blank=True)

    descripcion_falla = models.TextField()
    diagnostico = models.TextField(null=True, blank=True)
    solucion_aplicada = models.TextField(null=True, blank=True)
    materiales_usados = models.TextField(null=True, blank=True)

    horas_trabajadas = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True
    )

    es_nocturna = models.BooleanField(default=False)
    valor_total = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True
    )

    prioridad = models.CharField(
        max_length=10,
        choices=PRIORIDAD,
        default='NORMAL'
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADO,
        default='PENDIENTE'
    )

    resultado_servicio = models.CharField(
        max_length=30,
        choices=RESULTADO_SERVICIO,
        null=True,
        blank=True
    )

    requiere_regreso = models.BooleanField(default=False)
    requiere_cotizacion = models.BooleanField(default=False)
    cliente_conforme = models.BooleanField(null=True, blank=True)

    observacion_cierre = models.TextField(null=True, blank=True)

    aprobada_por_gerencia = models.BooleanField(default=False)
    observaciones_internas = models.TextField(null=True, blank=True)

    def save(self, *args, **kwargs):

        hoy = timezone.now().date()

        if not self.numero_caso:
            anio = timezone.now().year

            ultimo = Emergencia.objects.filter(
                numero_caso__startswith=f"EM-{anio}-"
            ).order_by("id").last()

            if ultimo and ultimo.numero_caso:
                try:
                    consecutivo = int(ultimo.numero_caso.split("-")[-1]) + 1
                except:
                    consecutivo = 1
            else:
                consecutivo = 1

            self.numero_caso = f"EM-{anio}-{consecutivo:06d}"

        if not self.tecnico:
            rotacion = RotacionTecnico.objects.filter(
                fecha_inicio_semana__lte=hoy,
                fecha_fin_semana__gte=hoy,
                activo=True
            ).first()

            if rotacion:
                self.tecnico = rotacion.tecnico

        hora = self.fecha_llamada.time()

        if hora >= time(21, 0) or hora <= time(6, 0):
            self.es_nocturna = True
        else:
            self.es_nocturna = False

        if self.cliente.tipo_contrato == '7X24':
            self.prioridad = 'ALTA'
        elif self.cliente.tipo_contrato == 'PREVENTIVO':
            self.prioridad = 'MEDIA'
        else:
            self.prioridad = 'NORMAL'

        if self.horas_trabajadas and self.tecnico:
            if self.es_nocturna:
                tarifa = self.tecnico.valor_hora_nocturna
            else:
                tarifa = self.tecnico.valor_hora_diurna

            self.valor_total = Decimal(self.horas_trabajadas) * Decimal(tarifa)

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.numero_caso or 'Sin caso'} - {self.cliente.nombre}"
# =========================
# ROTACION
# =========================

class RotacionTecnico(models.Model):

    tecnico = models.ForeignKey(Tecnico, on_delete=models.CASCADE)

    fecha_inicio_semana = models.DateField()
    fecha_fin_semana = models.DateField()

    es_fin_de_semana = models.BooleanField(default=False)
    activo = models.BooleanField(default=True)

    def __str__(self):
        tipo = "Fin de Semana" if self.es_fin_de_semana else "Semana"
        return f"{self.tecnico.nombre} - {tipo}"
    
from django.core.exceptions import ValidationError
from dateutil.relativedelta import relativedelta  # pip install python-dateutil


class LavadoTanque(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE)
    tecnicos_asignados = models.ManyToManyField(
        'Tecnico', blank=True, related_name='lavados_asignados',
        help_text='Equipo autorizado para reportar este lavado programado.',
    )
    fecha_programada = models.DateField()

    ejecutado = models.BooleanField(default=False)
    fecha_ejecucion = models.DateField(null=True, blank=True)

    motivo_no_ejecucion = models.TextField(null=True, blank=True)

    # Para control interno (igual que tu idea de aprobación/publicación)
    aprobado = models.BooleanField(default=False)
    publicado_cliente = models.BooleanField(default=False)

    servicio = models.OneToOneField(
        "Emergencia",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="programacion_lavado",
    )
    actividad = models.OneToOneField(
        "ActividadTecnico",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="programacion_lavado",
    )
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="lavados_programados",
    )

    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    @property
    def fecha_vigente(self):
        return self.fecha_reprogramada if self.reprogramado and self.fecha_reprogramada else self.fecha_programada
    def __str__(self):
        return f"{self.cliente.nombre} - {self.fecha_programada}"
# Reprogramación
    reprogramado = models.BooleanField(default=False)
    fecha_reprogramada = models.DateField(null=True, blank=True)
    motivo_reprogramacion = models.TextField(null=True, blank=True)    

    class Meta:
        unique_together = ("cliente", "fecha_programada")
        ordering = ("-fecha_programada",)

    def clean(self):
        # Si no se ejecutó y la fecha ya pasó, debería tener motivo (opcional, pero recomendado)
        if not self.ejecutado and self.fecha_programada and self.fecha_programada < timezone.now().date():
            if self.motivo_no_ejecucion is None or str(self.motivo_no_ejecucion).strip() == "":
                # No lo obligo siempre para no bloquear, pero lo puedes activar si quieres
                pass

    def __str__(self):
        estado = "Ejecutado" if self.ejecutado else "Pendiente"
        return f"{self.cliente.nombre} - {self.fecha_programada} - {estado}"   
    
class EquipoUnidad(models.Model):

    TIPO_EQUIPO = [
        ("BOMBA_IMPULSION", "Motobomba de impulsión"),
        ("BOMBA_PRESION", "Motobomba de presión"),
        ("HIDROFLOW", "Hidroflow"),
        ("TABLERO", "Tablero eléctrico"),
        ("VALVULERIA", "Válvulería"),
        ("OTRO", "Otro"),
    ]

    ESTADO = [
        ("OPERATIVO", "Operativo"),
        ("FUERA_SERVICIO", "Fuera de servicio"),
        ("EN_REPARACION", "En reparación"),
    ]

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.CASCADE,
        related_name="equipos"
    )

    torre = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    ubicacion = models.CharField(
        max_length=150,
        null=True,
        blank=True
    )

    tipo = models.CharField(
        max_length=30,
        choices=TIPO_EQUIPO
    )

    cantidad = models.PositiveIntegerField(default=1)

    codigo_activo = models.CharField(
        max_length=50,
        unique=True,
        null=True,
        blank=True
    )

    nombre_equipo = models.CharField(
        max_length=150,
        null=True,
        blank=True,
        help_text="Ejemplo: Bomba de presión No. 2"
    )

    marca = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    modelo = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    serie = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    potencia = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    voltaje = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    control = models.CharField(
        max_length=100,
        null=True,
        blank=True
    )

    valor_comercial = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True
    )

    fecha_instalacion = models.DateField(
        null=True,
        blank=True
    )

    anio_fabricacion = models.PositiveIntegerField(
        null=True,
        blank=True
    )

    placa_identificada = models.BooleanField(
        default=False
    )

    informacion_validada = models.BooleanField(
        default=False
    )

    fecha_levantamiento = models.DateField(
        null=True,
        blank=True
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADO,
        default="OPERATIVO"
    )

    causa_fuera_servicio = models.TextField(
        null=True,
        blank=True
    )

    ultima_revision = models.DateField(
        null=True,
        blank=True
    )

    observaciones = models.TextField(
        null=True,
        blank=True
    )

    class Meta:
        ordering = ("cliente__nombre", "tipo")

    def __str__(self):
        nombre = self.nombre_equipo or self.get_tipo_display()
        return f"{self.cliente.nombre} - {nombre}"


class CotizacionEquipo(models.Model):

    ESTADO = [
        ("NO_REQUIERE", "No requiere"),
        ("PENDIENTE_ENVIO", "Pendiente de envío"),
        ("ENVIADA", "Enviada"),
        ("PENDIENTE_APROBACION", "Pendiente de aprobación"),
        ("APROBADA", "Aprobada"),
        ("RECHAZADA", "Rechazada"),
    ]

    equipo = models.ForeignKey(
        EquipoUnidad,
        on_delete=models.CASCADE,
        related_name="cotizaciones"
    )

    estado = models.CharField(
        max_length=25,
        choices=ESTADO,
        default="PENDIENTE_ENVIO"
    )

    valor = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True
    )

    fecha_envio = models.DateField(
        null=True,
        blank=True
    )

    observaciones = models.TextField(
        null=True,
        blank=True
    )

    creado_en = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        ordering = ("-creado_en",)

    def __str__(self):
        return f"Cotización - {self.equipo} - {self.get_estado_display()}"

from django.contrib.auth.models import User

class UsuarioCliente(models.Model):

    user = models.OneToOneField(User, on_delete=models.CASCADE)
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE)

    def __str__(self):
        return f"{self.user.username} - {self.cliente.nombre}"

# =========================================
# USUARIO DE ADMINISTRACION
# =========================================

class UsuarioAdministracion(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="perfil_administracion",
    )

    administracion = models.ForeignKey(
        Administracion,
        on_delete=models.PROTECT,
        related_name="usuarios",
    )

    activo = models.BooleanField(default=True)

    def __str__(self):
        return (
            f"{self.user.username} - "
            f"{self.administracion.nombre}"
        )    
class ClienteAsignado(models.Model):
    usuario_cliente = models.ForeignKey(
        UsuarioCliente,
        on_delete=models.CASCADE,
        related_name="clientes_asignados"
    )

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.CASCADE,
        related_name="usuarios_asignados"
    )

    principal = models.BooleanField(default=False)
    activo = models.BooleanField(default=True)

    class Meta:
        unique_together = ("usuario_cliente", "cliente")
        ordering = ["-principal", "cliente__nombre"]

    def __str__(self):
        return f"{self.usuario_cliente.user.username} - {self.cliente.nombre}"    
class TanqueUnidad(models.Model):

    TIPO_TANQUE = [
        ("IMPULSION", "Tanque de impulsión"),
        ("TERRAZA", "Tanque de terraza"),
        ("HIDRONEUMATICO", "Tanque hidroneumático"),
        ("OTRO", "Otro"),
    ]

    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="tanques")
    torre = models.CharField(max_length=100, null=True, blank=True)
    ubicacion = models.CharField(max_length=150, null=True, blank=True)
    tipo_tanque = models.CharField(max_length=30, choices=TIPO_TANQUE)
    cantidad = models.PositiveIntegerField(default=1)
    material = models.CharField(max_length=100, null=True, blank=True)
    capacidad = models.CharField(max_length=100, null=True, blank=True)
    observaciones = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.cliente.nombre} - {self.get_tipo_tanque_display()}"


class DistribucionUnidad(models.Model):
    cliente = models.ForeignKey(Cliente, on_delete=models.CASCADE, related_name="distribuciones")
    torre = models.CharField(max_length=100, null=True, blank=True)
    cantidad_pisos = models.PositiveIntegerField(null=True, blank=True)
    presion_desde = models.PositiveIntegerField(null=True, blank=True)
    presion_hasta = models.PositiveIntegerField(null=True, blank=True)
    gravedad_desde = models.PositiveIntegerField(null=True, blank=True)
    gravedad_hasta = models.PositiveIntegerField(null=True, blank=True)
    observaciones = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.cliente.nombre} - {self.torre}"
class EventoServicio(models.Model):

    servicio = models.ForeignKey(
        Emergencia,
        on_delete=models.CASCADE,
        related_name="eventos"
    )

    fecha = models.DateTimeField(auto_now_add=True)

    titulo = models.CharField(max_length=120)

    descripcion = models.TextField(blank=True)

    usuario = models.CharField(max_length=100, blank=True)

    icono = models.CharField(max_length=20, default="📌")

    class Meta:
        ordering = ["fecha"]

    def __str__(self):
        return f"{self.servicio.id} - {self.titulo}"
# =========================
# BITÁCORA OPERATIVA
# =========================

class BitacoraOperativa(models.Model):
    sector = models.ForeignKey(SectorCliente, on_delete=models.PROTECT, null=True, blank=True, related_name="bitacoras")

    def clean(self):
        super().clean()
        validar_sector_cliente(self)
        if self.sector_id:
            casos = []
            if self.servicio_id:
                casos.append(self.servicio)
            if self.actividad_id and self.actividad.servicio_id:
                casos.append(self.actividad.servicio)
            for caso in casos:
                if caso.cliente_id != self.cliente_id or (caso.sector_id and caso.sector_id != self.sector_id):
                    raise ValidationError({"sector": "El sector debe coincidir con el cliente y sector del servicio relacionado."})


    TIPO = [
        ("ACTIVIDAD_TECNICA", "Actividad técnica"),
        ("LLAMADA_CLIENTE", "Llamada de cliente"),
        ("REUNION", "Reunión"),
        ("REGRESO", "Regreso a unidad"),
        ("COTIZACION", "Cotización pendiente"),
        ("COMPROMISO", "Compromiso"),
        ("MATERIAL", "Material o repuesto pendiente"),
        ("ENTREGA_TURNO", "Entrega de turno"),
        ("NOTA_INTERNA", "Nota interna"),
        ("OTRO", "Otro"),
    ]

    PRIORIDAD = [
        ("BAJA", "Baja"),
        ("MEDIA", "Media"),
        ("ALTA", "Alta"),
        ("URGENTE", "Urgente"),
    ]

    ESTADO = [
        ("PENDIENTE", "Pendiente"),
        ("EN_SEGUIMIENTO", "En seguimiento"),
        ("CERRADO", "Cerrado"),
        ("IMPORTADO", "Importado / por revisar"),
    ]

    titulo = models.CharField(
        max_length=180,
    )

    tipo = models.CharField(
        max_length=30,
        choices=TIPO,
        default="NOTA_INTERNA",
    )

    descripcion = models.TextField()

    accion_pendiente = models.TextField(
        blank=True,
        null=True,
    )

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bitacoras",
    )
    actividad = models.ForeignKey(
        "ActividadTecnico",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bitacoras",
        verbose_name="Actividad técnica relacionada",
        help_text="Actividad realizada por el técnico relacionada con esta novedad.",
    )
    tecnico = models.ForeignKey(
        Tecnico,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bitacoras",
    )

    servicio = models.ForeignKey(
        Emergencia,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bitacoras",
    )

    responsable = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bitacoras_asignadas",
    )

    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="bitacoras_creadas",
    )

    prioridad = models.CharField(
        max_length=15,
        choices=PRIORIDAD,
        default="MEDIA",
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADO,
        default="PENDIENTE",
    )

    fecha_compromiso = models.DateTimeField(
        null=True,
        blank=True,
    )

    fecha_cierre = models.DateTimeField(
        null=True,
        blank=True,
    )

    visible_cliente = models.BooleanField(
        default=False,
        help_text="Permite mostrar esta novedad en el portal del cliente.",
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = (
            "estado",
            "-prioridad",
            "fecha_compromiso",
            "-creado",
        )
        verbose_name = "Bitácora operativa"
        verbose_name_plural = "Bitácoras operativas"

    def save(self, *args, **kwargs):
        if self.estado == "CERRADO" and self.fecha_cierre is None:
            self.fecha_cierre = timezone.now()

        if self.estado != "CERRADO":
            self.fecha_cierre = None

        super().save(*args, **kwargs)

    @property
    def vencida(self):
        return (
            self.estado != "CERRADO"
            and self.fecha_compromiso
            and self.fecha_compromiso < timezone.now()
        )

    def __str__(self):
        cliente = self.cliente.nombre if self.cliente else "Sin unidad"
        return f"{self.titulo} - {cliente}"

# =========================================================
# CATÁLOGO MAESTRO DE ACCESORIOS
# =========================================================

class Accesorio(models.Model):

    codigo = models.CharField(
        max_length=50,
        unique=True,
    )

    descripcion = models.CharField(
        max_length=250,
    )

    activo = models.BooleanField(
        default=True,
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["descripcion"]
        verbose_name = "Accesorio"
        verbose_name_plural = "Accesorios"

    def __str__(self):
        # Al usuario solo le mostramos la descripción.
        return self.descripcion
    # =========================================================
# REMISIONES DE ACCESORIOS A TÉCNICOS
# =========================================================

class SecuenciaRemision(models.Model):
    """Consecutivo anual reservado dentro de la transacción de la entrega."""

    anio = models.PositiveIntegerField(primary_key=True)
    ultimo = models.PositiveBigIntegerField(default=0)


class RemisionTecnico(models.Model):

    archivada_prueba_en = models.DateTimeField(
        null=True, blank=True, editable=False, db_index=True,
        help_text="Fecha de archivo de esta remisión identificada como prueba.",
    )
    archivada_prueba_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, editable=False,
        related_name="remisiones_prueba_archivadas",
    )
    motivo_archivo_prueba = models.TextField(blank=True, editable=False)

    ESTADO = [
        ("PENDIENTE", "Pendiente de conciliar"),
        ("CONCILIADA", "Conciliada"),
    ]

    numero_remision = models.CharField(
        max_length=50,
        unique=True,
        blank=True,
        verbose_name="Número de remisión",
        help_text="SIGOB asigna el número automáticamente al guardar la entrega.",
    )

    fecha = models.DateTimeField(
        default=timezone.now,
    )

    tecnico = models.ForeignKey(
        Tecnico,
        on_delete=models.PROTECT,
        related_name="remisiones",
    )

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="remisiones_tecnicas",
    )

    servicio = models.ForeignKey(
        Emergencia,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="remisiones",
        help_text="Caso 7x24 relacionado, si existe.",
    )

    entregado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="remisiones_entregadas",
    )

    observaciones = models.TextField(
        blank=True,
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADO,
        default="PENDIENTE",
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["-fecha", "-id"]
        verbose_name = "Remisión de técnico"
        verbose_name_plural = "Remisiones de técnicos"

    def save(self, *args, **kwargs):
        if self.numero_remision:
            return super().save(*args, **kwargs)

        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        anterior = self.numero_remision
        try:
            with transaction.atomic(using=using):
                anio = timezone.localdate().year
                secuencias = SecuenciaRemision.objects.using(using)
                secuencia, creada = secuencias.get_or_create(anio=anio)
                secuencia = secuencias.select_for_update().get(pk=anio)
                prefijo = f"REM-{anio}-"
                remisiones = type(self).objects.using(using)
                if creada:
                    # Conserva el consecutivo si ya existían números con este formato.
                    for numero in remisiones.filter(
                        numero_remision__startswith=prefijo,
                    ).values_list("numero_remision", flat=True):
                        sufijo = numero[len(prefijo):]
                        if sufijo.isascii() and sufijo.isdecimal():
                            secuencia.ultimo = max(secuencia.ultimo, int(sufijo))
                while True:
                    secuencia.ultimo += 1
                    numero = f"{prefijo}{secuencia.ultimo:06d}"
                    if not remisiones.filter(numero_remision=numero).exists():
                        break
                secuencia.save(using=using, update_fields=["ultimo"])
                self.numero_remision = numero
                return super().save(*args, **kwargs)
        except Exception:
            self.numero_remision = anterior
            raise

    @property
    def esta_conciliada(self):
        detalles = self.detalles.all()

        if not detalles.exists():
            return False

        return all(detalle.esta_conciliado for detalle in detalles)

    def __str__(self):
        return (
            f"Remisión {self.numero_remision} - "
            f"{self.tecnico.nombre} - {self.cliente.nombre}"
        )


class DetalleRemision(models.Model):

    remision = models.ForeignKey(
        RemisionTecnico,
        on_delete=models.CASCADE,
        related_name="detalles",
    )

    accesorio = models.ForeignKey(
        Accesorio,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="detalles_remision",
        help_text=(
            "Accesorio del catálogo. Los campos de código y descripción "
            "conservan la información histórica de la remisión."
        ),
    )

    codigo_accesorio = models.CharField(
        max_length=50,
        blank=True,
    )

    descripcion_accesorio = models.CharField(
        max_length=250,
    )

    cantidad_entregada = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )

    cantidad_utilizada = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )

    cantidad_devuelta = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
    )

    observaciones = models.TextField(
        blank=True,
    )

    @property
    def cantidad_pendiente(self):
        return (
            self.cantidad_entregada
            - self.cantidad_utilizada
            - self.cantidad_devuelta
        )

    @property
    def esta_conciliado(self):
        return self.cantidad_pendiente == Decimal("0.00")

    def actualizar_utilizado_desde_informes(self):
        total = self.usos_en_actividades.aggregate(
            total=models.Sum("cantidad"),
        )["total"] or Decimal("0.00")

        # Las remisiones anteriores podían haber sido conciliadas a mano.
        # Esa información histórica nunca debe disminuirse automáticamente.
        total = max(self.cantidad_utilizada, total)

        if self.cantidad_utilizada != total:
            self.cantidad_utilizada = total
            self.save(update_fields=["cantidad_utilizada"])

        return total

    def save(self, *args, **kwargs):
        if self.accesorio_id:
            accesorio = self.accesorio
            self.codigo_accesorio = accesorio.codigo
            self.descripcion_accesorio = accesorio.descripcion

        super().save(*args, **kwargs)

    def __str__(self):
        return (
            f"{self.descripcion_accesorio} - "
            f"Remisión {self.remision.numero_remision}"
        )
   # =========================================================
# ACTIVIDADES / VISITAS DE TÉCNICOS
# =========================================================

class ActividadTecnico(models.Model):

    TIPO_ACTIVIDAD = [
        ("CORRECTIVO", "Correctivo"),
        ("LAVADO", "Lavado de tanques"),
        ("DIAGNOSTICO", "Visita de diagnóstico"),
        ("REGRESO", "Regreso a unidad"),
        ("GARANTIA", "Garantía"),
        ("PREVENTIVO", "Mantenimiento preventivo"),
        ("INSTALACION", "Instalación"),
        ("OTRO", "Otro"),
    ]

    RESULTADO = [
        ("OPERATIVO", "Equipo operativo"),
        ("OPERATIVO_PROVISIONAL", "Operativo provisional"),
        ("PENDIENTE_REPUESTO", "Pendiente repuesto"),
        ("REQUIERE_COTIZACION", "Requiere cotización"),
        ("REQUIERE_REGRESO", "Requiere regreso"),
        ("NO_SOLUCIONADO", "No solucionado"),
    ]

    archivada_prueba_en = models.DateTimeField(
        null=True, blank=True, editable=False, db_index=True,
        help_text="Fecha de archivo de una actividad identificada como prueba.",
    )
    archivada_prueba_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, editable=False,
        related_name="actividades_prueba_archivadas",
    )

    tecnico = models.ForeignKey(
        Tecnico,
        on_delete=models.PROTECT,
        related_name="actividades",
    )

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="actividades_tecnicas",
    )

    servicio = models.ForeignKey(
        Emergencia,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="actividades_tecnicas",
    )

    remision = models.ForeignKey(
        "RemisionTecnico",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="actividades",
        help_text="Remisión de accesorios relacionada con esta actividad.",
    )

    tipo_actividad = models.CharField(
        max_length=30,
        choices=TIPO_ACTIVIDAD,
        default="CORRECTIVO",
    )

    modalidad_correctivo = models.CharField(
        max_length=10, blank=True, default="",
        choices=[("NORMAL", "Normal"), ("EMERGENCIA", "Emergencia"),
                 ("EXTENDIDO", "Horario extendido")],
        verbose_name="Modalidad reportada del correctivo",
        help_text="Declaración del técnico, sujeta a verificación para pago.",
    )

    fecha = models.DateField(
        default=timezone.localdate,
    )

    hora_llegada = models.TimeField(
        null=True,
        blank=True,
        verbose_name="Hora de llegada a la unidad",
    )

    hora_salida = models.TimeField(
        null=True,
        blank=True,
        verbose_name="Hora de salida de la unidad",
    )

    diagnostico = models.TextField(
        blank=True,
    )

    labor_realizada = models.TextField()

    resultado = models.CharField(
        max_length=30,
        choices=RESULTADO,
        null=True,
        blank=True,
    )

    requiere_regreso = models.BooleanField(
        default=False,
    )

    requiere_cotizacion = models.BooleanField(
        default=False,
    )

    observaciones = models.TextField(
        blank=True,
    )

    numero_informe = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True,
        help_text="Consecutivo asignado cuando el técnico envía el informe.",
    )

    enviado_en = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Fecha y hora del servidor en que el técnico envió el informe.",
    )

    solicitud_sincronizacion = models.UUIDField(
        null=True,
        blank=True,
        unique=True,
        editable=False,
        help_text=(
            "Identificador generado en el dispositivo para impedir envíos "
            "y consumos duplicados al recuperar la conexión."
        ),
    )

    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="actividades_tecnicas_registradas",
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    @property
    def duracion_en_sitio(self):
        if not self.hora_llegada or not self.hora_salida:
            return None

        from datetime import datetime, timedelta

        llegada = datetime.combine(
            self.fecha,
            self.hora_llegada,
        )

        salida = datetime.combine(
            self.fecha,
            self.hora_salida,
        )

        # Si la atención termina después de medianoche.
        if salida < llegada:
            salida += timedelta(days=1)

        diferencia = salida - llegada
        minutos_totales = int(
            diferencia.total_seconds() // 60
        )

        horas = minutos_totales // 60
        minutos = minutos_totales % 60

        if horas and minutos:
            return f"{horas} h {minutos} min"

        if horas:
            return f"{horas} h"

        return f"{minutos} min"

    class Meta:
        ordering = [
            "-fecha",
            "-hora_llegada",
            "-id",
        ]
        verbose_name = "Actividad de técnico"
        verbose_name_plural = "Actividades de técnicos"

    def __str__(self):
        return (
            f"{self.fecha} - "
            f"{self.tecnico.nombre} - "
            f"{self.cliente.nombre}"
        )

    # =========================================================
# ACCESORIOS UTILIZADOS EN UNA ACTIVIDAD
# =========================================================

class AccesorioActividad(models.Model):

    actividad = models.ForeignKey(
        ActividadTecnico,
        on_delete=models.CASCADE,
        related_name="accesorios_utilizados",
    )

    accesorio = models.ForeignKey(
        Accesorio,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="usos_en_actividades",
    )

    detalle_remision = models.ForeignKey(
        DetalleRemision,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="usos_en_actividades",
        help_text="Renglón de la remisión que respalda este consumo.",
    )

    es_otro = models.BooleanField(
        default=False,
    )

    descripcion_otro = models.CharField(
        max_length=250,
        blank=True,
    )

    cantidad = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=1,
    )

    observacion = models.TextField(
        blank=True,
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "Accesorio utilizado"
        verbose_name_plural = "Accesorios utilizados"

    def __str__(self):

        if self.es_otro:
            descripcion = self.descripcion_otro or "Otro accesorio"
        elif self.accesorio:
            descripcion = self.accesorio.descripcion
        else:
            descripcion = "Accesorio sin identificar"

        return f"{descripcion} x {self.cantidad}"

# =========================================================
# PROGRAMACIÓN DE MANTENIMIENTOS PREVENTIVOS
# =========================================================

class ProgramacionMantenimientoPreventivo(models.Model):

    ESTADO = [
        ("PROGRAMADO", "Programado"),
        ("EN_PROCESO", "En proceso"),
        ("PENDIENTE_REVISION", "Pendiente de revisión"),
        ("DEVUELTO", "Devuelto para corregir"),
        ("PUBLICADO", "Aprobado y publicado"),
        ("EJECUTADO", "Ejecutado antes del nuevo flujo"),
        ("REPROGRAMADO", "Reprogramado"),
        ("CANCELADO", "Cancelado"),
    ]

    sector = models.ForeignKey(
        SectorCliente,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="preventivos_programados",
    )

    def clean(self):
        super().clean()
        validar_sector_cliente(self)

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="preventivos_programados",
    )

    tecnico = models.ForeignKey(
        Tecnico,
        on_delete=models.PROTECT,
        related_name="preventivos_programados",
        null=True,
        blank=True,
    )

    fecha_programada = models.DateField()

    hora_programada = models.TimeField(
        null=True,
        blank=True,
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADO,
        default="PROGRAMADO",
    )

    observaciones = models.TextField(
        blank=True,
    )

    fecha_reprogramada = models.DateField(
        null=True,
        blank=True,
    )

    motivo_reprogramacion = models.TextField(
        blank=True,
    )

    actividad = models.OneToOneField(
        ActividadTecnico,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="programacion_preventiva",
    )

    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="preventivos_programados_creados",
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = [
            "fecha_programada",
            "hora_programada",
            "id",
        ]
        verbose_name = "Programación de mantenimiento preventivo"
        verbose_name_plural = "Programaciones de mantenimientos preventivos"

    @property
    def fecha_vigente(self):
        return self.fecha_reprogramada or self.fecha_programada

    def __str__(self):
        return (
            f"{self.fecha_programada} - "
            f"{self.cliente.nombre} - "
            f"{self.tecnico.nombre if self.tecnico_id else 'Sin asignar'}"
        )

# =========================================================
# MANTENIMIENTO PREVENTIVO
# =========================================================

class EventoProgramacionPreventivo(models.Model):
    programacion = models.ForeignKey(
        ProgramacionMantenimientoPreventivo, on_delete=models.PROTECT,
        related_name="eventos_programacion",
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name="eventos_programacion_preventivos",
    )
    accion = models.CharField(max_length=30)
    detalles = models.JSONField(default=dict)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado", "-pk"]


class MantenimientoPreventivo(models.Model):

    RESULTADO = [
        ("SIN_NOVEDAD", "Mantenimiento realizado sin anomalías"),
        ("CON_NOVEDAD", "Mantenimiento realizado con anomalías"),
    ]

    ESTADO_REVISION = [
        ("BORRADOR", "Borrador del técnico"),
        ("PENDIENTE", "Pendiente de revisión"),
        ("DEVUELTO", "Devuelto para corregir"),
        ("PUBLICADO", "Aprobado y publicado"),
        ("LEGADO", "Ejecutado antes del nuevo flujo"),
    ]

    ESTADO_ANOMALIA = [
        ("NO_APLICA", "Sin anomalías"),
        ("PENDIENTE_RESPUESTA", "Pendiente de respuesta del cliente"),
        ("PENDIENTE_COTIZACION", "Pendiente de cotización"),
        ("INCLUIDO_PRESUPUESTO", "Incluido en presupuesto del cliente"),
        ("APROBADA", "Corrección aprobada"),
        ("APLAZADA", "Corrección aplazada"),
        ("NO_APROBADA", "Corrección no aprobada"),
        ("CORRECTIVO_CREADO", "Servicio correctivo creado"),
        ("CERRADA", "Anomalía cerrada"),
    ]

    actividad = models.OneToOneField(
        ActividadTecnico,
        on_delete=models.CASCADE,
        related_name="preventivo",
    )

    control_nivel = models.TextField(
        blank=True,
    )

    tablero_electrico = models.TextField(
        blank=True,
    )

    novedades = models.TextField(
        blank=True,
    )

    resultado_preventivo = models.CharField(
        max_length=20,
        choices=RESULTADO,
        null=True,
        blank=True,
    )

    estado_revision = models.CharField(
        max_length=20,
        choices=ESTADO_REVISION,
        default="BORRADOR",
    )

    estado_anomalia = models.CharField(
        max_length=30,
        choices=ESTADO_ANOMALIA,
        default="NO_APLICA",
    )

    cliente_informado = models.BooleanField(default=False)

    fecha_cliente_informado = models.DateTimeField(
        null=True,
        blank=True,
    )

    medio_notificacion = models.CharField(
        max_length=120,
        blank=True,
        help_text="Ejemplo: llamada, correo electrónico o reunión.",
    )

    revisado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="preventivos_revisados",
    )

    revisado_en = models.DateTimeField(
        null=True,
        blank=True,
    )

    observaciones_revision = models.TextField(blank=True)

    documento_cliente = models.OneToOneField(
        "portal_cliente.DocumentoCliente",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mantenimiento_preventivo",
    )

    codigo_verificacion = models.UUIDField(
        default=uuid.uuid4,
        unique=True,
        editable=False,
    )

    persona_recibe = models.CharField(
        max_length=150,
        blank=True,
    )

    cargo_recibe = models.CharField(
        max_length=120,
        blank=True,
    )

    firma_recibido = models.FileField(
        upload_to="preventivos/firmas/%Y/%m/",
        null=True,
        blank=True,
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["-creado"]
        verbose_name = "Mantenimiento preventivo"
        verbose_name_plural = "Mantenimientos preventivos"

    def __str__(self):
        return (
            f"Preventivo - "
            f"{self.actividad.cliente.nombre} - "
            f"{self.actividad.fecha}"
        )


class SolicitudSincronizacionPreventivo(models.Model):
    solicitud = models.UUIDField(unique=True, editable=False)
    preventivo = models.ForeignKey(
        MantenimientoPreventivo,
        on_delete=models.CASCADE,
        related_name="solicitudes_sincronizacion",
    )
    accion = models.CharField(max_length=40)
    respuesta = models.JSONField(default=dict)
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["creado", "id"]
        verbose_name = "Solicitud de sincronización preventiva"
        verbose_name_plural = "Solicitudes de sincronización preventiva"

    def __str__(self):
        return f"{self.accion} - {self.solicitud}"


class SeguimientoAnomaliaPreventivo(models.Model):
    preventivo = models.ForeignKey(
        MantenimientoPreventivo,
        on_delete=models.CASCADE,
        related_name="seguimientos_anomalia",
    )
    estado_anterior = models.CharField(max_length=30, blank=True)
    estado_nuevo = models.CharField(
        max_length=30,
        choices=MantenimientoPreventivo.ESTADO_ANOMALIA,
    )
    observacion = models.TextField(blank=True)
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="seguimientos_anomalias_preventivas",
    )
    creado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado", "-id"]
        verbose_name = "Seguimiento de anomalía preventiva"
        verbose_name_plural = "Seguimientos de anomalías preventivas"

    def __str__(self):
        return f"{self.preventivo} - {self.get_estado_nuevo_display()}"


# =========================================================
# MEDICIONES DE EQUIPOS DURANTE PREVENTIVO
# =========================================================

class MedicionEquipoPreventivo(models.Model):

    ESTADO = [
        ("OPERATIVO", "Operativo"),
        ("CON_NOVEDAD", "Operativo con novedad"),
        ("FUERA_SERVICIO", "Fuera de servicio"),
        ("NO_REVISADO", "No revisado"),
    ]

    preventivo = models.ForeignKey(
        MantenimientoPreventivo,
        on_delete=models.CASCADE,
        related_name="mediciones_equipos",
    )

    equipo = models.ForeignKey(
        EquipoUnidad,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="mediciones_preventivas",
    )

    nombre_equipo = models.CharField(
        max_length=180,
        blank=True,
        help_text="Nombre guardado como referencia histórica.",
    )

    voltaje_medido = models.CharField(
        max_length=50,
        blank=True,
    )

    corriente_medida = models.CharField(
        max_length=50,
        blank=True,
    )

    estado = models.CharField(
        max_length=25,
        choices=ESTADO,
        default="OPERATIVO",
    )

    observaciones = models.TextField(
        blank=True,
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "Medición de equipo en preventivo"
        verbose_name_plural = "Mediciones de equipos en preventivos"

    def __str__(self):
        nombre = (
            self.nombre_equipo
            or (
                str(self.equipo)
                if self.equipo
                else "Equipo"
            )
        )
        return f"{nombre} - {self.preventivo.actividad.fecha}"


# =========================================================
# REVISIÓN DE COMPONENTES HIDRÁULICOS
# =========================================================

class RevisionComponentePreventivo(models.Model):

    TIPO = [
        ("VALVULA", "Válvula"),
        ("CHEQUE", "Cheque"),
        ("FLOTADOR", "Flotador mecánico"),
        ("PRESOSTATO", "Presostato"),
        ("MANOMETRO", "Manómetro"),
        ("OTRO", "Otro"),
    ]

    ESTADO = [
        ("OK", "Funciona correctamente"),
        ("CON_NOVEDAD", "Presenta novedad"),
        ("REQUIERE_CAMBIO", "Requiere cambio"),
        ("NO_APLICA", "No aplica"),
    ]

    preventivo = models.ForeignKey(
        MantenimientoPreventivo,
        on_delete=models.CASCADE,
        related_name="componentes_revisados",
    )

    tipo = models.CharField(
        max_length=30,
        choices=TIPO,
    )

    estado = models.CharField(
        max_length=30,
        choices=ESTADO,
        default="OK",
    )

    observaciones = models.TextField(
        blank=True,
    )

    class Meta:
        ordering = ["tipo", "id"]
        verbose_name = "Componente revisado en preventivo"
        verbose_name_plural = "Componentes revisados en preventivos"

    def __str__(self):
        return f"{self.get_tipo_display()} - {self.get_estado_display()}"


# =========================================================
# REVISIÓN DE TANQUES HIDRONEUMÁTICOS
# =========================================================

class RevisionTanquePreventivo(models.Model):

    preventivo = models.ForeignKey(
        MantenimientoPreventivo,
        on_delete=models.CASCADE,
        related_name="tanques_revisados",
    )

    tanque = models.ForeignKey(
        TanqueUnidad,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="revisiones_preventivas",
    )

    descripcion_tanque = models.CharField(
        max_length=180,
        blank=True,
        help_text="Descripción guardada como referencia histórica.",
    )

    capacidad = models.CharField(
        max_length=100,
        blank=True,
    )

    precarga_aire = models.CharField(
        max_length=100,
        blank=True,
    )

    observaciones = models.TextField(
        blank=True,
    )

    class Meta:
        ordering = ["id"]
        verbose_name = "Revisión de tanque en preventivo"
        verbose_name_plural = "Revisiones de tanques en preventivos"

    def __str__(self):
        descripcion = (
            self.descripcion_tanque
            or (
                str(self.tanque)
                if self.tanque
                else "Tanque"
            )
        )
        return descripcion

class SeguimientoBitacora(models.Model):
    """Entradas históricas; la aplicación solo permite agregarlas y consultarlas."""
    TIPO = [("COMENTARIO", "Seguimiento"), ("EDICION", "Cambio de datos"), ("ADJUNTO", "Archivo adjunto")]
    bitacora = models.ForeignKey(
        BitacoraOperativa, on_delete=models.PROTECT, related_name="seguimientos",
    )
    autor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
        related_name="seguimientos_bitacora", editable=False,
    )
    autor_nombre = models.CharField(max_length=254, editable=False)
    creado = models.DateTimeField(auto_now_add=True)
    tipo = models.CharField(max_length=12, choices=TIPO, default="COMENTARIO", editable=False)
    comentario = models.TextField(blank=True, editable=False)
    cambios = models.JSONField(default=list, blank=True, editable=False)
    solicitud = models.UUIDField(null=True, unique=True, editable=False)

    class Meta:
        ordering = ("-creado", "-pk")
        verbose_name = "Seguimiento de bitácora"
        verbose_name_plural = "Seguimientos de bitácora"

    def __str__(self):
        return f"{self.get_tipo_display()} #{self.pk} · {self.bitacora}"


class AdjuntoBitacora(models.Model):
    """Archivo privado asociado a una entrada del historial de la novedad."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    seguimiento = models.OneToOneField(
        SeguimientoBitacora, on_delete=models.PROTECT, related_name="adjunto",
    )
    nombre_original = models.CharField(max_length=200, editable=False)
    ruta_privada = models.CharField(max_length=200, editable=False)
    tamano = models.PositiveBigIntegerField(editable=False)
    tipo_mime = models.CharField(max_length=100, editable=False)
    sha256 = models.CharField(max_length=64, editable=False)

    class Meta:
        ordering = ("-seguimiento__creado",)
        verbose_name = "Adjunto de bitácora"
        verbose_name_plural = "Adjuntos de bitácora"

    def __str__(self):
        return self.nombre_original


class OrigenNotaKeep(models.Model):
    """Origen conservado de una novedad importada; una entrada por día y referencia."""
    bitacora = models.OneToOneField(BitacoraOperativa, on_delete=models.PROTECT, related_name="origen_keep")
    clave = models.CharField(max_length=64, unique=True)
    huella_texto = models.CharField(max_length=64)
    fecha_original = models.DateField()
    referencia_original = models.CharField(max_length=200)
    archivo_original = models.CharField(max_length=500)
    texto_original = models.TextField()
    nota_original = models.JSONField()
    posiciones = models.JSONField()
    vinculo_importado = models.JSONField()
    lote_sha256 = models.CharField(max_length=64)
    importado = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Origen de nota Keep"
        verbose_name_plural = "Orígenes de notas Keep"
        ordering = ("fecha_original", "pk")

    def __str__(self):
        return f"Keep {self.fecha_original}: {self.referencia_original}"


class RecepcionDevolucionRemision(models.Model):
    """Constancia de cada recepción física; no reemplaza el historial previo."""
    detalle = models.ForeignKey(DetalleRemision, on_delete=models.PROTECT, related_name="recepciones")
    cantidad = models.DecimalField(max_digits=10, decimal_places=2)
    cantidad_acumulada = models.DecimalField(max_digits=10, decimal_places=2)
    recibido_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                     related_name="devoluciones_remision_recibidas")
    recibido_en = models.DateTimeField(default=timezone.now, editable=False)
    observaciones = models.TextField(blank=True)

    class Meta:
        ordering = ["-recibido_en", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["detalle", "cantidad_acumulada"], name="recepcion_remision_acumulada_unica"),
            models.CheckConstraint(condition=models.Q(cantidad__gt=0), name="recepcion_remision_cantidad_positiva"),
            models.CheckConstraint(condition=models.Q(cantidad_acumulada__gte=models.F("cantidad")), name="recepcion_remision_acumulada_valida"),
        ]

    def __str__(self):
        return f"Recepción {self.detalle_id}: {self.cantidad} — {self.recibido_en}"


class TurnoGuardia(models.Model):
    telefono = models.ForeignKey(
        Tecnico, on_delete=models.PROTECT, related_name="guardias_telefono",
        verbose_name="Responsable del teléfono",
    )
    atencion = models.ForeignKey(
        Tecnico, on_delete=models.PROTECT, related_name="guardias_atencion",
        verbose_name="Técnico de atención",
    )
    inicio = models.DateTimeField(verbose_name="Inicio de la guardia")
    fin = models.DateTimeField(verbose_name="Fin de la guardia")
    activo = models.BooleanField(default=True)
    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="guardias_programadas",
    )
    creado_en = models.DateTimeField(auto_now_add=True)
    cancelada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
        related_name="guardias_finalizadas",
    )
    cancelada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-inicio", "-pk"]
        constraints = [
            models.CheckConstraint(condition=models.Q(fin__gt=models.F("inicio")),
                name="guardia_fin_despues_inicio"),
            models.CheckConstraint(condition=~models.Q(telefono=models.F("atencion")),
                name="guardia_dos_tecnicos_distintos"),
        ]

    def clean(self):
        super().clean()
        from .guardias import tecnicos_guardia_disponibles
        errores = {}
        if self.inicio and self.fin:
            if settings.USE_TZ and (timezone.is_naive(self.inicio) or timezone.is_naive(self.fin)):
                errores["inicio"] = "Indique fecha y hora con zona horaria."
            elif self.fin <= self.inicio:
                errores["fin"] = "El fin debe ser posterior al inicio."
            elif self.activo and type(self).objects.filter(
                activo=True, inicio__lt=self.fin, fin__gt=self.inicio,
            ).exclude(pk=self.pk).exists():
                errores["inicio"] = "Ya existe una guardia activa que coincide con este horario."
        if self.telefono_id and self.telefono_id == self.atencion_id:
            errores["atencion"] = "Seleccione un técnico distinto del responsable del teléfono."
        if self.activo:
            admitidos = set(tecnicos_guardia_disponibles().values_list("pk", flat=True))
            for campo in ("telefono", "atencion"):
                valor = getattr(self, campo + "_id")
                if valor and valor not in admitidos:
                    errores[campo] = "Seleccione un técnico activo con usuario interno activo."
        if self.pk and type(self).objects.filter(pk=self.pk, servicios__isnull=False).exists():
            anterior = type(self).objects.get(pk=self.pk)
            if any(getattr(self, c) != getattr(anterior, c)
                   for c in ("telefono_id", "atencion_id", "inicio", "fin")):
                errores["inicio"] = (
                    "Esta guardia ya tiene llamadas. Finalícela y programe el relevo "
                    "para conservar los responsables originales."
                )
        if errores:
            raise ValidationError(errores)

    def save(self, *args, **kwargs):
        with transaction.atomic():
            # Serializa la programación incluso cuando los turnos usan técnicos diferentes.
            list(Tecnico.objects.select_for_update().order_by("pk").values_list("pk", flat=True))
            if self.pk:
                type(self).objects.select_for_update().get(pk=self.pk)
            self.full_clean()
            return super().save(*args, **kwargs)

    def __str__(self):
        return f"Guardia {self.pk or 'nueva'}: {self.telefono} / {self.atencion}"


# Retiros de accesorios realizados directamente durante la guardia.
from .modelos_retiros_guardia import RetiroAccesoriosGuardia, DetalleRetiroGuardia

from .modelos_informe_lavado import InformeLavado, TanqueInformeLavado, FotoInformeLavado, JornadaLavado, EventoLavado
