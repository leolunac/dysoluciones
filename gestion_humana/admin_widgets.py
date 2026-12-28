"""Archivos privados en admin: enlaces por la vista protegida, nunca storage.url."""
from django import forms
from django.urls import reverse


class ArchivoPrivadoAdminWidget(forms.ClearableFileInput):
    template_name='gestion_humana/widgets/admin_archivo_seguro.html'

    def is_initial(self,value):
        return bool(value and getattr(value,'name',None))

    def get_context(self,name,value,attrs):
        contexto=super().get_context(name,value,attrs)
        instancia=getattr(value,'instance',None)
        modelos={'empleado':'foto','contratolaboral':'contrato',
            'afiliacionseguridadsocial':'afiliacion','certificacionempleado':'certificacion',
            'documentoempleado':'documento'}
        tipo=modelos.get(instancia._meta.model_name) if instancia is not None else None
        if tipo and instancia.pk and self.is_initial(value):
            contexto['widget']['descarga_url']=reverse('gestion_humana:descargar_archivo',args=[tipo,instancia.pk])
        return contexto
