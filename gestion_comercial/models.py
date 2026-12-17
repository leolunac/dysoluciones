from decimal import Decimal

from django.conf import settings
from django.db import models

from operacion.models import Cliente


class Liquidacion(models.Model):
    informes_referencia = models.ManyToManyField(
        "operacion.ActividadTecnico", blank=True,
        related_name="liquidaciones_referencia", editable=False,
    )
    diagnostico_revisado = models.TextField(blank=True, editable=False)
    trabajo_revisado = models.TextField(blank=True, editable=False)
    concepto_revisado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        null=True, blank=True, editable=False,
        related_name="conceptos_liquidacion_revisados",
    )
    concepto_revisado_en = models.DateTimeField(null=True, blank=True, editable=False)

    @property
    def concepto_para_facturacion(self):
        return self.trabajo_revisado or self.descripcion

    es_prueba = models.BooleanField(
        default=False, editable=False, db_index=True,
        help_text="Liquidación de prueba excluida del panel y del consolidado comercial.",
    )


    ESTADOS = [
        ("BORRADOR", "Borrador"),
        ("REVISION", "Pendiente de revisión"),
        ("DEVUELTA", "Devuelta para corrección"),
        ("APROBADA", "Aprobada"),
        ("LISTA_FACTURAR", "Lista para facturar"),
        ("FACTURADA", "Facturada"),
        ("ANULADA", "Anulada"),
]
    

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="liquidaciones_comerciales",
    )

    descripcion = models.TextField(
        verbose_name="Descripción / concepto",
    )

    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default="BORRADOR",
        db_index=True,
    )

    # =========================
    # VALORES
    # =========================

    subtotal_materiales = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    mano_obra = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    horas_adicionales = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    transporte = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    otros_costos = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    valor_sin_iva = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    valor_iva = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    valor_total = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    # =========================
    # CONTROL Y APROBACIÓN
    # =========================

    creado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="liquidaciones_creadas",
    )

    revisado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="liquidaciones_revisadas",
    )

    observaciones_revision = models.TextField(
        blank=True,
    )

    fecha_creacion = models.DateTimeField(
        auto_now_add=True,
    )

    fecha_actualizacion = models.DateTimeField(
        auto_now=True,
    )

    fecha_revision = models.DateTimeField(
        null=True,
        blank=True,
    )

    fecha_facturacion = models.DateTimeField(
        null=True,
        blank=True,
    )

    numero_factura = models.CharField(
        max_length=50,
        blank=True,
        help_text="Número de factura generado posteriormente en SIIGO.",
    )

    class Meta:
        ordering = ["-fecha_creacion"]
        verbose_name = "Liquidación comercial"
        verbose_name_plural = "Liquidaciones comerciales"

    # =====================================================
    # RECÁLCULO AUTOMÁTICO
    # =====================================================

    def recalcular_totales(self):
        if self.pk:
            from operacion.modelos_informe_lavado import InformeLavado
            informe=InformeLavado.objects.filter(liquidacion_id=self.pk).first()
            if informe:
                from .lavados_facturacion import totales
                return totales(self,informe)
        if self.pk:
            from .modelos_costeo import CosteoServicio
            if CosteoServicio.objects.filter(liquidacion_id=self.pk).exists():
                from .costeo_servicios import recalcular_costeo
                return recalcular_costeo(self)

        detalles = self.detalles.all()

        materiales = sum((d.subtotal for d in detalles if d.tipo == "MATERIAL"), Decimal("0.00"))
        mano_obra = sum((d.subtotal for d in detalles if d.tipo == "MANO_OBRA"), Decimal("0.00"))
        horas = sum((d.subtotal for d in detalles if d.tipo == "HORA_ADICIONAL"), Decimal("0.00"))
        transporte = sum((d.subtotal for d in detalles if d.tipo == "TRANSPORTE"), Decimal("0.00"))
        otros = sum((d.subtotal for d in detalles if d.tipo in ["AUXILIO", "OTRO"]), Decimal("0.00"))

        valor_sin_iva = materiales + mano_obra + horas + transporte + otros
        valor_iva = valor_sin_iva * Decimal("0.19")
        valor_total = valor_sin_iva + valor_iva

        self.subtotal_materiales = materiales
        self.mano_obra = mano_obra
        self.horas_adicionales = horas
        self.transporte = transporte
        self.otros_costos = otros
        self.valor_sin_iva = valor_sin_iva
        self.valor_iva = valor_iva
        self.valor_total = valor_total

        self.save(update_fields=[
            "subtotal_materiales", "mano_obra", "horas_adicionales",
            "transporte", "otros_costos", "valor_sin_iva",
            "valor_iva", "valor_total", "fecha_actualizacion",
        ])

    def __str__(self):
        return (
            f"Liquidación #{self.pk} - "
            f"{self.cliente}"
        )


# =========================================================
# DETALLE DE LA LIQUIDACIÓN
# =========================================================

class DetalleLiquidacion(models.Model):

    TIPO = [
        ("MATERIAL", "Material / accesorio"),
        ("MANO_OBRA", "Mano de obra"),
        ("HORA_ADICIONAL", "Hora adicional"),
        ("TRANSPORTE", "Transporte"),
        ("AUXILIO", "Auxilio"),
        ("OTRO", "Otro costo"),
    ]

    liquidacion = models.ForeignKey(
        Liquidacion,
        on_delete=models.CASCADE,
        related_name="detalles",
    )
    catalogo = models.ForeignKey(
    "CatalogoPrecio",
    on_delete=models.PROTECT,
    null=True,
    blank=True,
    related_name="detalles_liquidacion",
    verbose_name="Accesorio del catálogo",
    )
    tipo = models.CharField(
        max_length=20,
        choices=TIPO,
    )

    descripcion = models.CharField(
        max_length=250,
    )

    cantidad = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=1,
    )

    valor_unitario = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    subtotal = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    observaciones = models.TextField(
        blank=True,
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    def save(self, *args, **kwargs):

        self.subtotal = (
            self.cantidad
            * self.valor_unitario
        )

        super().save(*args, **kwargs)

        self.liquidacion.recalcular_totales()

    def delete(self, *args, **kwargs):

        liquidacion = self.liquidacion

        super().delete(*args, **kwargs)

        liquidacion.recalcular_totales()

    def __str__(self):
        return (
            f"{self.get_tipo_display()} - "
            f"{self.descripcion}"
        )


# =========================================================
# CATÁLOGO DE PRECIOS
# =========================================================

class CatalogoPrecio(models.Model):

    codigo = models.CharField(
    max_length=50,
    unique=True,
    )

    descripcion = models.CharField(
        max_length=250,
        unique=True,
    )

    valor = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    activo = models.BooleanField(
        default=True,
    )

    actualizado = models.DateTimeField(
        auto_now=True,
    )

    class Meta:
        ordering = ["descripcion"]
        verbose_name = "Precio"
        verbose_name_plural = "Catálogo de precios"

    def __str__(self):
        return self.descripcion


# =========================================================
# REVISIÓN COMERCIAL DE MATERIALES UTILIZADOS
# =========================================================

class RevisionMaterialUtilizado(models.Model):

    cotizacion_incluida = models.ForeignKey(
        "Cotizacion", on_delete=models.PROTECT, null=True, blank=True,
        related_name="materiales_incluidos", editable=False,
    )
    cotizacion_numero_snapshot = models.CharField(max_length=50, blank=True, editable=False)

    ESTADOS = [
        ("PENDIENTE", "Pendiente de revisión"),
        ("FACTURAR", "Facturar"),
        ("INCLUIDO_CONTRATO", "Incluido en contrato"),
        ("INCLUIDO_COTIZACION", "Incluido en cotización"),
        ("GARANTIA", "Garantía"),
        ("CORTESIA", "Cortesía"),
        ("NO_FACTURABLE", "No facturable"),
    ]

    consumo = models.OneToOneField(
        "operacion.AccesorioActividad",
        on_delete=models.PROTECT,
        related_name="revision_facturacion",
    )

    estado = models.CharField(
        max_length=25,
        choices=ESTADOS,
        default="PENDIENTE",
        db_index=True,
    )

    catalogo_precio = models.ForeignKey(
        CatalogoPrecio,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revisiones_materiales",
    )

    detalle_liquidacion = models.OneToOneField(
        DetalleLiquidacion,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="revision_material_origen",
        help_text=(
            "Detalle de liquidación creado a partir de este consumo. "
            "Impide incluir el mismo material más de una vez."
        ),
    )

    codigo_snapshot = models.CharField(max_length=50, blank=True)
    descripcion_snapshot = models.CharField(max_length=250)
    cantidad_snapshot = models.DecimalField(
        max_digits=10,
        decimal_places=2,
    )
    valor_unitario_sugerido = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
    )

    observaciones = models.TextField(blank=True)

    revisado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="materiales_comerciales_revisados",
    )
    revisado_en = models.DateTimeField(null=True, blank=True)
    creado = models.DateTimeField(auto_now_add=True)
    actualizado = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(
            condition=(models.Q(estado="INCLUIDO_COTIZACION", cotizacion_incluida__isnull=False)
                | (~models.Q(estado="INCLUIDO_COTIZACION") & models.Q(cotizacion_incluida__isnull=True))),
            name="material_cotizacion_segun_clasificacion",
        )]
        ordering = ["-consumo__actividad__fecha", "-consumo_id"]
        verbose_name = "Revisión comercial de material utilizado"
        verbose_name_plural = "Revisiones comerciales de materiales utilizados"

    def __str__(self):
        return f"{self.descripcion_snapshot} - {self.get_estado_display()}"


# =========================================================
# TARIFAS OPERATIVAS
# =========================================================

class TarifaOperativa(models.Model):

    TIPO = [
        ("HORA_NORMAL", "Hora normal"),
        ("HORA_NOCTURNA", "Hora nocturna"),
        ("SABADO", "Sábado"),
        ("DOMINGO_FESTIVO", "Domingo / Festivo"),
        ("AUXILIO", "Auxilio"),
        ("TRANSPORTE", "Transporte"),
        ("OTRO", "Otro"),
    ]

    tipo = models.CharField(
        max_length=30,
        choices=TIPO,
    )

    nombre = models.CharField(
        max_length=150,
    )

    valor = models.DecimalField(
        max_digits=14,
        decimal_places=2,
    )

    activo = models.BooleanField(
        default=True,
    )

    observaciones = models.TextField(
        blank=True,
    )

    class Meta:
        ordering = ["tipo", "nombre"]
        verbose_name = "Tarifa operativa"
        verbose_name_plural = "Tarifas operativas"

    def __str__(self):
        return (
            f"{self.nombre} - "
            f"${self.valor}"
        )
# =========================================================
# COTIZACIONES
# =========================================================

class Cotizacion(models.Model):
    es_prueba = models.BooleanField(
        default=False, editable=False,
        help_text="Cotización de prueba excluida de la gráfica del panel gerencial.",
    )

    ORIGENES = [
        ("UNIDAD_NUEVA", "Unidad nueva"),
        ("SOLICITUD_CLIENTE", "Solicitud del cliente"),
        ("ACTIVIDAD_TECNICA", "Actividad técnica"),
        ("CASO_7X24", "Caso 7x24"),
        ("OTRO", "Otro"),
    ]

    ESTADOS = [
        ("BORRADOR", "Borrador"),
        ("ELABORADA", "Elaborada"),
        ("LISTA_ENVIAR", "Lista para enviar al cliente"),
        ("ENVIADA", "Enviada al cliente"),
        ("APROBADA", "Aprobada"),
        ("RECHAZADA", "Rechazada"),
        ("ANULADA", "Anulada"),
    ]

    cliente = models.ForeignKey(
        Cliente,
        on_delete=models.PROTECT,
        related_name="cotizaciones",
    )

    origen = models.CharField(
        max_length=30,
        choices=ORIGENES,
        default="SOLICITUD_CLIENTE",
        db_index=True,
    )

    asunto = models.CharField(
        max_length=250,
        verbose_name="Asunto / concepto",
    )

    descripcion = models.TextField(
        blank=True,
        verbose_name="Descripción",
    )
    concepto_comercial = models.TextField(
        blank=True,
        verbose_name="Concepto comercial",
    )

    alcance_tecnico = models.TextField(
        blank=True,
        verbose_name="Alcance técnico",
    )
    estado = models.CharField(
        max_length=20,
        choices=ESTADOS,
        default="BORRADOR",
        db_index=True,
    )

    # -----------------------------------------------------
    # RELACIONES OPERATIVAS OPCIONALES
    # -----------------------------------------------------

    servicio = models.ForeignKey(
    "operacion.Emergencia",
    on_delete=models.SET_NULL,
    null=True,
    blank=True,
    related_name="cotizaciones",
    )

    actividad = models.ForeignKey(
        "operacion.ActividadTecnico",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cotizaciones",
    )

    bitacora = models.ForeignKey(
        "operacion.BitacoraOperativa",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cotizaciones",
    )

    # -----------------------------------------------------
    # VALORES
    # -----------------------------------------------------

    subtotal_costos = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    porcentaje_utilidad = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        verbose_name="Utilidad (%)",
    )

    valor_utilidad = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    valor_sin_iva = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    porcentaje_iva = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("19.00"),
    )

    valor_iva = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    valor_total = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    # -----------------------------------------------------
    # CONTROL
    # -----------------------------------------------------

    elaborado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="cotizaciones_elaboradas",
    )

    aprobado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="cotizaciones_aprobadas",
        null=True,
        blank=True,
    )

    fecha_aprobacion = models.DateTimeField(
        null=True,
        blank=True,
    )

    fecha_creacion = models.DateTimeField(
        auto_now_add=True,
    )

    fecha_emision = models.DateField(
        null=True,
        blank=True,
        verbose_name="Fecha de emisión",
    )

    fecha_actualizacion = models.DateTimeField(
        auto_now=True,
    )

    fecha_envio = models.DateTimeField(
        null=True,
        blank=True,
    )

    fecha_respuesta = models.DateTimeField(
        null=True,
        blank=True,
    )

    observaciones = models.TextField(
        blank=True,
    )

    # -----------------------------------------------------
    # DATOS COMERCIALES
    # -----------------------------------------------------

    numero_cotizacion = models.CharField(
        max_length=30,
        blank=True,
        unique=True,
        null=True,
        verbose_name="Número de cotización",
        help_text="Se genera automáticamente, por ejemplo COT-2026-0003.",
    )

    vigencia_dias = models.PositiveIntegerField(
        default=30,
        verbose_name="Validez de la oferta (días)",
    )

    forma_pago = models.TextField(
        blank=True,
        verbose_name="Forma de pago",
        help_text="Ej.: 50% anticipo y 50% contra entrega.",
    )
    class Meta:
        ordering = ["-fecha_creacion"]
        verbose_name = "Cotización"
        verbose_name_plural = "Cotizaciones"

    def recalcular_totales(self):

        subtotal_costos = sum(
            (detalle.subtotal for detalle in self.detalles.all()),
            Decimal("0.00"),
        )

        valor_utilidad = (
            subtotal_costos
            * self.porcentaje_utilidad
            / Decimal("100.00")
        )

        valor_sin_iva = subtotal_costos + valor_utilidad

        valor_iva = (
            valor_sin_iva
            * self.porcentaje_iva
            / Decimal("100.00")
        )

        valor_total = valor_sin_iva + valor_iva

        self.subtotal_costos = subtotal_costos
        self.valor_utilidad = valor_utilidad
        self.valor_sin_iva = valor_sin_iva
        self.valor_iva = valor_iva
        self.valor_total = valor_total

        self.save(update_fields=[
            "subtotal_costos",
            "valor_utilidad",
            "valor_sin_iva",
            "valor_iva",
            "valor_total",
            "fecha_actualizacion",
        ])

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)

        if not self.numero_cotizacion and self.pk:
            numero = f"COT-{self.fecha_creacion.year}-{self.pk:04d}"
            type(self).objects.filter(pk=self.pk).update(
                numero_cotizacion=numero
            )
            self.numero_cotizacion = numero

    def __str__(self):
        return (
            f"Cotización #{self.pk} - "
            f"{self.cliente}"
        )
class ImagenCotizacion(models.Model):
    cotizacion = models.ForeignKey(
        Cotizacion,
        on_delete=models.CASCADE,
        related_name="imagenes",
    )

    imagen = models.ImageField(
        upload_to="cotizaciones/%Y/%m/",
    )

    descripcion = models.CharField(
        max_length=200,
        blank=True,
    )

    fecha_carga = models.DateTimeField(
        auto_now_add=True,
    )

    class Meta:
        ordering = ["fecha_carga"]
        verbose_name = "Imagen de cotización"
        verbose_name_plural = "Imágenes de cotización"

    def __str__(self):
        return f"Imagen cotización {self.cotizacion_id}"

# =========================================================
# DETALLE DE COTIZACIÓN
# =========================================================

class DetalleCotizacion(models.Model):
    TIPO = [
        ("MATERIAL", "Material / accesorio"),
        ("MANO_OBRA", "Mano de obra"),
        ("HORA_ADICIONAL", "Hora adicional"),
        ("TRANSPORTE", "Transporte"),
        ("AUXILIO", "Auxilio"),
        ("OTRO", "Otro concepto"),
    ]

    tipo = models.CharField(
        max_length=20,
        choices=TIPO,
        default="MATERIAL",
    )

    cotizacion = models.ForeignKey(
        Cotizacion,
        on_delete=models.CASCADE,
        related_name="detalles",
    )

    catalogo = models.ForeignKey(
        CatalogoPrecio,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="detalles_cotizacion",
        verbose_name="Artículo del catálogo",
    )

    descripcion = models.CharField(
        max_length=250,
    )

    cantidad = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=1,
    )

    valor_unitario = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    subtotal = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=0,
    )

    observaciones = models.TextField(
        blank=True,
    )

    creado = models.DateTimeField(
        auto_now_add=True,
    )

    def save(self, *args, **kwargs):

        self.subtotal = (
            self.cantidad
            * self.valor_unitario
        )

        super().save(*args, **kwargs)

        self.cotizacion.recalcular_totales()

    def delete(self, *args, **kwargs):

        cotizacion = self.cotizacion

        super().delete(*args, **kwargs)

        cotizacion.recalcular_totales()

    def __str__(self):
        return (
            f"{self.descripcion} - "
            f"{self.cantidad}"
        )


class RevisionConceptoLiquidacion(models.Model):
    liquidacion = models.ForeignKey(Liquidacion, on_delete=models.PROTECT, related_name="historial_concepto")
    diagnostico_anterior = models.TextField(blank=True)
    trabajo_anterior = models.TextField(blank=True)
    diagnostico_nuevo = models.TextField()
    trabajo_nuevo = models.TextField()
    motivo = models.TextField()
    informes_originales = models.JSONField(default=list)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="historial_conceptos_liquidacion")
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado_en", "-pk"]


class CambioClasificacionMaterial(models.Model):
    revision = models.ForeignKey(RevisionMaterialUtilizado, on_delete=models.PROTECT, related_name="historial_clasificacion")
    anterior = models.JSONField(default=dict)
    nueva = models.JSONField(default=dict)
    registrado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cambios_clasificacion_materiales")
    registrado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado_en", "-pk"]


from .modelos_costeo import ConfiguracionCosteo, CosteoServicio, LineaCosteo, EventoCosteo
