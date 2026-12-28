from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from . import test_tablero_horas as fixtures
from .control_pagos_horas import registrar_accion
from .models import RevisionHorasTecnico


class BloqueoRevisionTests(TestCase):
    setUp=fixtures.TableroHorasTests.setUp
    datos=fixtures.TableroHorasTests.datos
    revision=fixtures.TableroHorasTests.revision
    tablero=fixtures.TableroHorasTests.tablero
    autorizar=fixtures.TableroHorasTests.autorizar
    aprobar=fixtures.TableroHorasTests.aprobar

    def comprobar_bloqueo(self):
        p=self.tablero()
        self.assertContains(p,'Revisar horas — bloqueado')
        self.assertContains(p,'disabled aria-disabled="true"')
        self.assertNotContains(p,f'href="{self.url}"')
        r=RevisionHorasTecnico.objects.first()
        self.assertContains(p,reverse('gestion_humana:detalle_horas',args=[r.pk]))
        self.assertContains(p,reverse('gestion_humana:gestionar_pago_horas',args=[r.pk]))

    def test_pendiente_puede_revisar(self):
        self.revision()
        self.assertContains(self.tablero(),f'href="{self.url}"')
        self.assertNotContains(self.tablero(),'Revisar horas — bloqueado')

    def test_aprobado_se_muestra_apagado_y_conserva_consultas(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        self.comprobar_bloqueo()

    def test_pagado_se_muestra_apagado_y_conserva_consultas(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        registrar_accion(self.usuario,self.a.pk,r.pk,'PAGAR',fecha_pago=timezone.localdate(),referencia='Prueba local')
        self.comprobar_bloqueo()

    def test_anular_aprobacion_sin_pagar_habilita_revision(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        registrar_accion(self.usuario,self.a.pk,r.pk,'ANULAR',motivo='Corrección autorizada')
        self.assertContains(self.tablero(),f'href="{self.url}"')
        self.assertNotContains(self.tablero(),'Revisar horas — bloqueado')

    def test_no_recalcula_ni_guarda_por_post_directo_una_atencion_aprobada(self):
        r=self.revision();self.autorizar();self.aprobar(r)
        for accion in ('calcular','guardar'):
            p=self.client.post(self.url,self.datos(version=1,accion=accion,hora_salida='19:00'))
            self.assertContains(p,'importe aprobado o pagado')
            self.assertIsNone(p.context['resultado'])
        self.assertEqual(RevisionHorasTecnico.objects.count(),1)
