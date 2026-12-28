from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import MinValueValidator
from django.db import models,transaction
from django.contrib.auth.models import Group


class TarifaAuxilioTransporte(models.Model):
    valor=models.DecimalField(max_digits=12,decimal_places=2,validators=[MinValueValidator(Decimal('0.01'))])
    motivo=models.CharField(max_length=1000)
    creado_por=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    creado=models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering=['-pk']

    def save(self,*args,**kwargs):
        if not self._state.adding:raise ValidationError('Conserve esta tarifa y registre una nueva para cambiar el valor.')
        self.full_clean()
        return super().save(*args,**kwargs)

    def delete(self,*args,**kwargs):
        raise ValidationError('Se conserva el historial de tarifas.')


def es_gerencia(usuario):
    return bool(usuario and usuario.is_authenticated and usuario.is_active and
        (usuario.is_superuser or usuario.groups.filter(name='GESTION_GERENCIA').exists()))


@transaction.atomic
def guardar_tarifa(usuario,valor,motivo,anterior):
    if not es_gerencia(usuario):raise PermissionDenied('Solo Gerencia puede configurar este valor.')
    # Serializa la primera configuración y los cambios de dos gerentes distintos.
    grupo,_=Group.objects.get_or_create(name='GESTION_GERENCIA')
    Group.objects.select_for_update().get(pk=grupo.pk)
    ultima=TarifaAuxilioTransporte.objects.order_by('-pk').first()
    if (ultima.pk if ultima else 0)!=anterior:
        raise ValidationError('El valor cambió en otra sesión. Recargue para revisar la última tarifa.')
    if not motivo.strip():raise ValidationError('Indique el motivo de la configuración.')
    return TarifaAuxilioTransporte.objects.create(valor=valor,motivo=motivo.strip(),creado_por=usuario)


def calcular_auxilio_diario(cantidad,valor,por_auxilio=2):
    if isinstance(cantidad,bool) or not isinstance(cantidad,int) or cantidad<0:
        raise ValueError('La cantidad de emergencias debe ser un entero no negativo.')
    if type(por_auxilio) is not int or por_auxilio<1:raise ValueError('El grupo de emergencias debe ser positivo.')
    ayudas=cantidad//por_auxilio
    if not ayudas:return {'emergencias':cantidad,'auxilios':0,'total':Decimal('0'),'estado':'NO_APLICA'}
    if valor is None:return {'emergencias':cantidad,'auxilios':ayudas,'total':None,'estado':'PENDIENTE_VALOR'}
    valor=Decimal(str(valor))
    if not valor.is_finite() or valor<=0:raise ValueError('El valor autorizado debe ser positivo.')
    return {'emergencias':cantidad,'auxilios':ayudas,'valor_unitario':valor,'total':valor*ayudas,'estado':'CALCULADO'}
