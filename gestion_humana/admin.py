from django.contrib import admin
from django.db import models
from .admin_widgets import ArchivoPrivadoAdminWidget

from .models import (
    AfiliacionSeguridadSocial,
    CertificacionEmpleado,
    ContratoLaboral,
    DocumentoEmpleado,
    Empleado,
    HistorialEmpleado,
)


class AdminArchivosPrivados(admin.ModelAdmin):
    formfield_overrides = {
        models.FileField: {'widget': ArchivoPrivadoAdminWidget},
        models.ImageField: {'widget': ArchivoPrivadoAdminWidget},
    }


@admin.register(Empleado)
class EmpleadoAdmin(AdminArchivosPrivados):
    list_display = (
        "numero_documento",
        "nombre_completo",
        "tipo_empleado",
        "cargo",
        "estado",
        "fecha_ingreso",
    )
    list_filter = ("tipo_empleado", "estado", "area")
    search_fields = ("numero_documento", "nombres", "apellidos", "cargo")
    readonly_fields = ("creado", "actualizado")


admin.site.register(ContratoLaboral, AdminArchivosPrivados)
admin.site.register(AfiliacionSeguridadSocial, AdminArchivosPrivados)
admin.site.register(CertificacionEmpleado, AdminArchivosPrivados)
admin.site.register(DocumentoEmpleado, AdminArchivosPrivados)
admin.site.register(HistorialEmpleado)
