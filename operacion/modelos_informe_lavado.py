"""Informe compartido de un lavado programado. Identidades solo para uso interno."""
import uuid
from pathlib import Path
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.db import models


def almacenamiento_lavados():
    return FileSystemStorage(location=Path(settings.BASE_DIR)/'private_media'/'lavados')


def archivo_lavado(instance, filename):
    return f'{instance._meta.model_name}/{uuid.uuid4().hex}{Path(filename).suffix.lower()}'


class InformeLavado(models.Model):
    ESTADOS = [('BORRADOR','En preparación'),('REVISION','Ejecutado · pendiente de revisión'),
               ('DEVUELTO','Devuelto para completar'),('APROBADO','Informe aprobado')]
    programacion = models.OneToOneField('operacion.LavadoTanque', on_delete=models.PROTECT, related_name='informe_compartido')
    liquidacion = models.OneToOneField('gestion_comercial.Liquidacion',on_delete=models.PROTECT,null=True,blank=True,related_name='informe_lavado')
    iva_liquidacion = models.DecimalField(max_digits=5,decimal_places=2,default=19)
    version_liquidacion = models.PositiveIntegerField(default=1)
    firma_nombre = models.CharField(max_length=180,blank=True)
    firma_cargo = models.CharField(max_length=120,blank=True)
    firma_imagen = models.FileField(storage=almacenamiento_lavados,upload_to=archivo_lavado,blank=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default='BORRADOR')
    version = models.PositiveIntegerField(default=1)
    contacto = models.CharField(max_length=180, blank=True)
    ubicacion = models.CharField(max_length=250, blank=True)
    procedimiento = models.TextField(blank=True)
    observaciones = models.TextField(blank=True)
    observacion_revision = models.TextField(blank=True)
    enviado_por = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name='+')
    enviado_en = models.DateTimeField(null=True,blank=True)
    aprobado_por = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,blank=True,related_name='+')
    aprobado_en = models.DateTimeField(null=True,blank=True)
    pdf = models.FileField(storage=almacenamiento_lavados, upload_to=archivo_lavado, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Lavado #{self.programacion_id} · {self.get_estado_display()}'


class TanqueInformeLavado(models.Model):
    TIPOS_AGUA = [('TRATADA','Agua tratada'),('LLUVIA','Agua lluvia'),('POTABLE','Agua potable')]
    tipo_agua = models.CharField(max_length=10,choices=TIPOS_AGUA,blank=True,default='')
    informe = models.ForeignKey(InformeLavado,on_delete=models.PROTECT,related_name='tanques')
    torre = models.CharField(max_length=100,help_text='Ejemplo: Torre 1, zona común o unidad sin torres.')
    tanque = models.CharField(max_length=150)
    capacidad = models.CharField(max_length=100,blank=True)
    estado_inicial = models.TextField(blank=True)
    trabajo_realizado = models.TextField(blank=True)
    estado_final = models.TextField(blank=True)
    orden = models.PositiveIntegerField(default=1)
    class Meta:
        ordering = ['orden','pk']
        constraints = [models.UniqueConstraint(fields=['informe','torre','tanque'],name='lavado_tanque_ubicacion_unica')]


class FotoInformeLavado(models.Model):
    ETAPAS = [('ANTES','Antes del lavado'),('DURANTE','Durante el lavado'),('DESPUES','Después del lavado')]
    tanque = models.ForeignKey(TanqueInformeLavado,on_delete=models.PROTECT,related_name='fotos')
    etapa = models.CharField(max_length=8,choices=ETAPAS)
    archivo = models.FileField(storage=almacenamiento_lavados,upload_to=archivo_lavado)
    descripcion = models.CharField(max_length=250,blank=True)
    orden = models.PositiveIntegerField(default=1)
    activa = models.BooleanField(default=True)
    cargada_por = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,related_name='+')
    cargada_en = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering=['etapa','orden','pk']


class JornadaLavado(models.Model):
    informe = models.ForeignKey(InformeLavado,on_delete=models.PROTECT,related_name='jornadas')
    tecnico = models.ForeignKey('operacion.Tecnico',on_delete=models.PROTECT)
    fecha = models.DateField()
    llegada = models.TimeField()
    salida = models.TimeField()
    actividad = models.OneToOneField('operacion.ActividadTecnico',on_delete=models.PROTECT,null=True,blank=True,related_name='jornada_lavado')
    class Meta:
        ordering=['fecha','tecnico__nombre','pk']
        constraints=[models.UniqueConstraint(fields=['informe','tecnico','fecha'],name='lavado_jornada_tecnico_fecha_unica')]


class EventoLavado(models.Model):
    programacion = models.ForeignKey('operacion.LavadoTanque',on_delete=models.PROTECT,related_name='historial_lavado')
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.SET_NULL,null=True,related_name='+')
    fecha = models.DateTimeField(auto_now_add=True)
    accion = models.CharField(max_length=40)
    datos = models.JSONField(default=dict)
    class Meta:
        ordering=['-fecha','-pk']


class FirmaRevisor(models.Model):
    usuario = models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name='firma_revisor_lavados')
    nombre = models.CharField(max_length=180)
    cargo = models.CharField(max_length=120)
    imagen = models.FileField(storage=almacenamiento_lavados,upload_to=archivo_lavado,blank=True)
    actualizado_en = models.DateTimeField(auto_now=True)
