import uuid
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from operacion.forms_guardias import LlamadaGuardiaForm
from operacion.guardias import (contexto_guardia_tecnico, finalizar_turno_guardia,
    guardia_recepcion_vigente, registrar_llamada_guardia)
from operacion.models import (Cliente, Emergencia, EventoServicio, SectorCliente,
    Tecnico, TurnoGuardia, UsuarioCliente)


class GuardiasTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.coord = User.objects.create_user("coord_guardia")
        cls.coord.groups.add(Group.objects.create(name="GESTION_COORDINADOR"))
        cls.receptor = User.objects.create_user("telefono_guardia")
        cls.ejecutor = User.objects.create_user("atencion_guardia")
        cls.ajeno = User.objects.create_user("tecnico_ajeno_guardia")
        cls.telefono = Tecnico.objects.create(user=cls.receptor, nombre="Receptor de guardia",
            valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.atencion = Tecnico.objects.create(user=cls.ejecutor, nombre="Ejecutor de guardia",
            valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.otro = Tecnico.objects.create(user=cls.ajeno, nombre="Técnico fuera de turno",
            valor_hora_diurna=1, valor_hora_nocturna=1)
        cls.cliente = Cliente.objects.create(nombre="Unidad guardia", tipo_contrato="7X24")
        cls.otra_unidad = Cliente.objects.create(nombre="Otra unidad guardia")
        cls.inactiva = Cliente.objects.create(nombre="Unidad inactiva", activo=False)
        cls.sector = SectorCliente.objects.create(cliente=cls.cliente, nombre="Torre 1")
        cls.sector_ajeno = SectorCliente.objects.create(cliente=cls.otra_unidad, nombre="Torre 2")

    def setUp(self):
        self.ahora = timezone.now()
        self.turno = TurnoGuardia.objects.create(telefono=self.telefono, atencion=self.atencion,
            inicio=self.ahora-timedelta(hours=1), fin=self.ahora+timedelta(hours=1), creado_por=self.coord)

    def datos(self, **extra):
        datos = {"cliente": str(self.cliente.pk), "sector": str(self.sector.pk),
            "tipo_servicio": "CORRECTIVO", "persona_llama": "Portería",
            "telefono_llama": "3001234567", "descripcion_falla": "Equipo sin presión",
            "solicitud": str(uuid.uuid4())}
        datos.update(extra)
        return datos

    def registrar(self, datos=None):
        form = LlamadaGuardiaForm(datos or self.datos())
        self.assertTrue(form.is_valid(), form.errors)
        return registrar_llamada_guardia(self.receptor, form)

    def test_solo_receptor_tiene_permiso_de_recepcion(self):
        self.assertEqual(guardia_recepcion_vigente(self.receptor), self.turno)
        self.assertIsNone(guardia_recepcion_vigente(self.ejecutor))
        self.assertIsNone(guardia_recepcion_vigente(self.ajeno))

    def test_inicio_incluido_fin_excluido(self):
        self.assertEqual(guardia_recepcion_vigente(self.receptor, self.turno.inicio), self.turno)
        self.assertIsNone(guardia_recepcion_vigente(self.receptor, self.turno.inicio-timedelta(microseconds=1)))
        self.assertIsNone(guardia_recepcion_vigente(self.receptor, self.turno.fin))

    def test_turno_vigente_durante_noche_que_cruza_medianoche(self):
        inicio = timezone.make_aware(timezone.datetime(2026, 12, 9, 18, 0))
        self.turno.inicio=inicio; self.turno.fin=inicio+timedelta(hours=13); self.turno.save()
        self.assertEqual(guardia_recepcion_vigente(self.receptor, inicio+timedelta(hours=8)), self.turno)

    def test_turno_fin_de_semana_y_festivo_sin_regla_de_dia(self):
        inicio = timezone.make_aware(timezone.datetime(2026, 12, 12, 7, 0))
        self.turno.inicio=inicio; self.turno.fin=inicio+timedelta(days=3); self.turno.save()
        self.assertEqual(guardia_recepcion_vigente(self.receptor, inicio+timedelta(days=2)), self.turno)

    def test_no_permite_mismo_tecnico_para_ambas_funciones(self):
        self.turno.atencion=self.telefono
        with self.assertRaises(ValidationError): self.turno.save()

    def test_no_permite_fin_anterior_al_inicio(self):
        self.turno.fin=self.turno.inicio
        with self.assertRaises(ValidationError): self.turno.save()

    def test_no_permite_guardias_superpuestas(self):
        with self.assertRaises(ValidationError):
            TurnoGuardia.objects.create(telefono=self.otro, atencion=self.atencion,
                inicio=self.ahora, fin=self.ahora+timedelta(hours=3), creado_por=self.coord)

    def test_permite_relevo_exactamente_al_final(self):
        siguiente=TurnoGuardia.objects.create(telefono=self.otro, atencion=self.telefono,
            inicio=self.turno.fin, fin=self.turno.fin+timedelta(hours=2), creado_por=self.coord)
        self.assertEqual(guardia_recepcion_vigente(self.ajeno, siguiente.inicio), siguiente)

    def test_receptor_sin_usuario_no_se_puede_programar(self):
        sin_usuario=Tecnico.objects.create(nombre="Sin usuario",valor_hora_diurna=1,valor_hora_nocturna=1)
        self.turno.telefono=sin_usuario
        with self.assertRaises(ValidationError): self.turno.save()

    def test_usuario_inactivo_pierde_acceso(self):
        self.receptor.is_active=False;self.receptor.save(update_fields=["is_active"])
        self.assertIsNone(guardia_recepcion_vigente(self.receptor))

    def test_tecnico_inactivo_pierde_acceso(self):
        Tecnico.objects.filter(pk=self.telefono.pk).update(activo=False)
        self.assertIsNone(guardia_recepcion_vigente(self.receptor))

    def test_ejecutor_inactivo_impide_nuevas_llamadas(self):
        Tecnico.objects.filter(pk=self.atencion.pk).update(activo=False)
        self.assertIsNone(guardia_recepcion_vigente(self.receptor))

    def test_perfil_externo_no_recibe_permiso(self):
        UsuarioCliente.objects.create(user=self.receptor,cliente=self.cliente)
        self.assertIsNone(guardia_recepcion_vigente(self.receptor))
        self.client.force_login(self.receptor)
        self.assertEqual(self.client.get(reverse("recepcion_guardia")).status_code,403)

    def test_registra_llamada_y_asigna_exclusivamente_al_ejecutor(self):
        caso,creado=self.registrar(self.datos(tecnico=str(self.otro.pk),
            recibido_por="Otra persona",recibido_por_usuario=str(self.ajeno.pk),
            guardia="999",estado="CERRADA",numero_caso="MANIPULADO"))
        self.assertTrue(creado)
        self.assertEqual(caso.tecnico_id,self.atencion.pk)
        self.assertEqual(caso.guardia_id,self.turno.pk)
        self.assertEqual(caso.recibido_por_usuario_id,self.receptor.pk)
        self.assertEqual(caso.recibido_por,self.receptor.username)
        self.assertEqual(caso.sector_id,self.sector.pk)
        self.assertEqual(caso.estado,"EN_PROCESO")
        self.assertEqual(caso.prioridad,"ALTA")
        self.assertRegex(caso.numero_caso,r"^EM-\d{4}-\d{6}$")
        evento=EventoServicio.objects.get(servicio=caso)
        self.assertEqual(evento.usuario,self.receptor.username)
        self.assertIn(self.atencion.nombre,evento.descripcion)
        self.assertFalse(self.receptor.groups.exists())

    def test_reenvio_de_misma_solicitud_no_duplica_caso_ni_evento(self):
        datos=self.datos();primero,creado=self.registrar(datos);segundo,creado=self.registrar(datos)
        self.assertEqual(primero.pk,segundo.pk);self.assertFalse(creado)
        self.assertEqual(Emergencia.objects.count(),1)
        self.assertEqual(EventoServicio.objects.count(),1)

    def test_solicitudes_distintas_crean_casos_distintos(self):
        primero,_=self.registrar();segundo,_=self.registrar()
        self.assertNotEqual(primero.numero_caso,segundo.numero_caso)

    def test_uuid_de_otro_usuario_no_revela_ni_reutiliza_caso(self):
        datos=self.datos();caso,_=self.registrar(datos)
        Emergencia.objects.filter(pk=caso.pk).update(recibido_por_usuario=self.ajeno)
        with self.assertRaises(ValidationError):self.registrar(datos)
        self.assertEqual(Emergencia.objects.count(),1)

    def test_unidad_inactiva_rechazada(self):
        form=LlamadaGuardiaForm(self.datos(cliente=str(self.inactiva.pk),sector=""))
        self.assertFalse(form.is_valid());self.assertIn("cliente",form.errors)

    def test_sector_de_otra_unidad_rechazado(self):
        form=LlamadaGuardiaForm(self.datos(sector=str(self.sector_ajeno.pk)))
        self.assertFalse(form.is_valid());self.assertIn("sector",form.errors)

    def test_falla_vacia_o_solicitud_ausente_no_crean_caso(self):
        for cambio in [{"descripcion_falla":""},{"solicitud":""}]:
            self.client.force_login(self.receptor)
            respuesta=self.client.post(reverse("recepcion_guardia"),self.datos(**cambio))
            self.assertEqual(respuesta.status_code,200)
        self.assertFalse(Emergencia.objects.exists())

    def test_turno_finaliza_entre_abrir_y_enviar(self):
        self.client.force_login(self.receptor)
        self.assertEqual(self.client.get(reverse("recepcion_guardia")).status_code,200)
        finalizar_turno_guardia(self.turno.pk,self.coord)
        self.assertEqual(self.client.post(reverse("recepcion_guardia"),self.datos()).status_code,403)
        self.assertFalse(Emergencia.objects.exists())

    def test_revalida_fin_dentro_de_transaccion(self):
        form=LlamadaGuardiaForm(self.datos());self.assertTrue(form.is_valid())
        with patch("operacion.guardias.guardia_recepcion_vigente",side_effect=[self.turno,None]):
            with self.assertRaises(PermissionDenied):registrar_llamada_guardia(self.receptor,form)
        self.assertFalse(Emergencia.objects.exists())

    def test_finalizacion_preserva_casos_y_registra_quien(self):
        caso,_=self.registrar();turno=finalizar_turno_guardia(self.turno.pk,self.coord)
        self.assertFalse(turno.activo);self.assertEqual(turno.cancelada_por_id,self.coord.pk)
        caso.refresh_from_db();self.assertEqual(caso.tecnico_id,self.atencion.pk)
        self.assertEqual(caso.guardia_id,self.turno.pk)
        self.assertIsNone(guardia_recepcion_vigente(self.receptor))

    def test_no_puede_reescribir_pareja_de_guardia_con_llamadas(self):
        self.registrar();self.turno.atencion=self.otro
        with self.assertRaises(ValidationError):self.turno.save()

    def test_finalizar_dos_veces_preserva_auditoria(self):
        primero=finalizar_turno_guardia(self.turno.pk,self.coord)
        segundo=finalizar_turno_guardia(self.turno.pk,self.coord)
        self.assertEqual(primero.cancelada_en,segundo.cancelada_en)

    def test_tecnico_no_puede_programar_ni_finalizar_guardias(self):
        self.client.force_login(self.receptor)
        self.assertEqual(self.client.get(reverse("gestionar_guardias")).status_code,403)
        self.assertEqual(self.client.post(reverse("gestionar_guardias"),{}).status_code,403)
        self.assertEqual(self.client.post(reverse("finalizar_guardia",args=[self.turno.pk])).status_code,403)
        self.turno.refresh_from_db();self.assertTrue(self.turno.activo)

    def test_finalizar_exige_post(self):
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get(reverse("finalizar_guardia",args=[self.turno.pk])).status_code,405)

    def test_pantalla_de_recepcion_solo_receptor_y_llamadas_del_turno(self):
        self.client.force_login(self.ejecutor)
        self.assertEqual(self.client.get(reverse("recepcion_guardia")).status_code,403)
        self.client.force_login(self.ajeno)
        self.assertEqual(self.client.get(reverse("recepcion_guardia")).status_code,403)
        self.client.force_login(self.receptor)
        respuesta=self.client.get(reverse("recepcion_guardia"))
        self.assertEqual(respuesta.status_code,200)
        self.assertContains(respuesta,"Guardar llamada y asignar servicio")
        self.assertNotContains(respuesta,'name="tecnico"')

    def test_post_crea_caso_y_reenvio_no_duplica(self):
        self.client.force_login(self.receptor);datos=self.datos()
        self.assertEqual(self.client.post(reverse("recepcion_guardia"),datos).status_code,302)
        self.assertEqual(self.client.post(reverse("recepcion_guardia"),datos).status_code,302)
        self.assertEqual(Emergencia.objects.count(),1)

    def test_coordinacion_programa_y_exige_dos_usuarios_activos(self):
        self.client.force_login(self.coord)
        def local(valor):return timezone.localtime(valor).strftime("%Y-%m-%dT%H:%M")
        respuesta=self.client.post(reverse("gestionar_guardias"),{
            "telefono":self.telefono.pk,"atencion":self.atencion.pk,
            "inicio":local(self.turno.fin+timedelta(minutes=5)),
            "fin":local(self.turno.fin+timedelta(hours=3)),
        })
        self.assertEqual(respuesta.status_code,302)
        self.assertEqual(TurnoGuardia.objects.count(),2)

    def test_programacion_get_renderiza(self):
        self.client.force_login(self.coord)
        respuesta=self.client.get(reverse("gestionar_guardias"))
        self.assertEqual(respuesta.status_code,200)
        self.assertContains(respuesta,"Programar una guardia")

    def test_contexto_panel_distingue_las_dos_funciones(self):
        self.assertTrue(contexto_guardia_tecnico(self.receptor,self.telefono)["recibe_guardia"])
        contexto=contexto_guardia_tecnico(self.ejecutor,self.atencion)
        self.assertEqual(contexto["guardia_turno"],self.turno)
        self.assertFalse(contexto["recibe_guardia"])
        self.assertIsNone(contexto_guardia_tecnico(self.ajeno,self.otro)["guardia_turno"])

    def test_panel_del_ejecutor_recibe_el_caso_nuevo(self):
        caso,_=self.registrar()
        self.client.force_login(self.ejecutor)
        respuesta=self.client.get(reverse("panel_tecnico"))
        self.assertEqual(respuesta.status_code,200)
        self.assertIn(caso,list(respuesta.context["servicios"]))
        self.assertNotContains(respuesta,"Registrar llamada y asignar servicio")
        self.client.force_login(self.receptor)
        respuesta=self.client.get(reverse("panel_tecnico"))
        self.assertContains(respuesta,"Registrar llamada y asignar servicio")
        self.assertNotIn(caso,list(respuesta.context["servicios"]))

    def test_servicio_anterior_y_rotacion_no_se_modifican(self):
        anterior=Emergencia.objects.create(cliente=self.cliente,tecnico=self.otro,
            numero_caso="HISTORICO-GUARDIA",descripcion_falla="Servicio anterior")
        self.registrar();anterior.refresh_from_db()
        self.assertEqual(anterior.tecnico_id,self.otro.pk)
        self.assertIsNone(anterior.guardia_id)
        self.assertIsNone(anterior.recibido_por_usuario_id)

    def test_vencida_no_crea_caso_aunque_formulario_sea_valido(self):
        form=LlamadaGuardiaForm(self.datos());self.assertTrue(form.is_valid())
        TurnoGuardia.objects.filter(pk=self.turno.pk).update(fin=self.ahora-timedelta(minutes=1))
        with self.assertRaises(PermissionDenied):registrar_llamada_guardia(self.receptor,form)
        self.assertFalse(Emergencia.objects.exists())

    def test_cliente_desactivado_despues_de_validar_no_se_registra(self):
        form=LlamadaGuardiaForm(self.datos());self.assertTrue(form.is_valid())
        Cliente.objects.filter(pk=self.cliente.pk).update(activo=False)
        with self.assertRaises(ValidationError):registrar_llamada_guardia(self.receptor,form)
        self.assertFalse(Emergencia.objects.exists())

    def test_fallo_de_auditoria_revierte_tambien_el_caso(self):
        form=LlamadaGuardiaForm(self.datos());self.assertTrue(form.is_valid())
        with patch("operacion.guardias.registrar_evento",side_effect=ValidationError("Evento fallido")):
            with self.assertRaises(ValidationError):registrar_llamada_guardia(self.receptor,form)
        self.assertFalse(Emergencia.objects.exists())

    def test_coordinador_con_perfil_externo_no_puede_programar(self):
        UsuarioCliente.objects.create(user=self.coord,cliente=self.cliente)
        self.client.force_login(self.coord)
        self.assertEqual(self.client.get(reverse("gestionar_guardias")).status_code,403)

    def test_guardia_no_abre_formulario_general_del_coordinador(self):
        self.client.force_login(self.receptor)
        self.assertEqual(self.client.get(reverse("nueva_llamada")).status_code,403)

    def test_panel_de_recepcion_no_muestra_llamadas_de_otros_turnos(self):
        self.registrar()
        anterior=Emergencia.objects.create(cliente=self.cliente,tecnico=self.otro,
            numero_caso="CASO-AJENO-OCULTO",descripcion_falla="Llamada ajena")
        self.client.force_login(self.receptor)
        respuesta=self.client.get(reverse("recepcion_guardia"))
        self.assertNotContains(respuesta,anterior.numero_caso)
        self.assertEqual(respuesta.context["llamadas"].count(),1)
