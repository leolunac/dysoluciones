from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.template import Template, RequestContext
from django.test import RequestFactory, TestCase
from operacion.models import Cliente, Tecnico, UsuarioCliente, UsuarioAdministracion
from operacion.templatetags.identidad_sigob import datos_identidad


class IdentidadPantallasTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user('facturacion_identidad',first_name='Ana',last_name='Pérez')
        self.request=RequestFactory().get('/')
        self.request.user=self.user

    def grupo(self,nombre):
        self.user.groups.add(Group.objects.get_or_create(name=nombre)[0])

    def render(self,compacto=False):
        codigo='{% load identidad_sigob %}{% identidad_sesion_sigob compacto=True %}' if compacto else '{% load identidad_sigob %}{% identidad_sesion_sigob %}'
        return Template(codigo).render(RequestContext(self.request,{}))

    def test_nombre_completo_cuenta_y_rol_especifico(self):
        self.grupo('GESTION_FACTURACION');html=self.render()
        self.assertIn('Ana Pérez',html);self.assertIn('Cuenta: facturacion_identidad',html);self.assertIn('Facturación',html)

    def test_cierre_de_sesion_es_post_con_csrf(self):
        html=self.render()
        self.assertIn('method="post"',html);self.assertIn('action="/logout/"',html)
        self.assertIn('name="csrfmiddlewaretoken"',html);self.assertNotIn('value=""',html)

    def test_anonimo_no_muestra_identidad_ni_logout(self):
        self.request.user=AnonymousUser();self.assertEqual(self.render().strip(),'')

    def test_cuenta_inactiva_no_muestra_identidad(self):
        self.user.is_active=False;self.assertEqual(self.render().strip(),'')

    def test_admin_se_identifica_sin_presentarse_como_facturador(self):
        self.user.is_superuser=True;self.grupo('GESTION_FACTURACION')
        self.assertEqual(datos_identidad(self.user)['rol'],'Administrador')

    def test_auxiliar_distinto_de_facturacion(self):
        self.grupo('GESTION_AUXILIAR');self.assertEqual(datos_identidad(self.user)['rol'],'Auxiliar comercial')

    def test_coordinacion_y_gerencia(self):
        self.grupo('GESTION_COORDINADOR');self.grupo('GESTION_GERENCIA')
        self.assertEqual(datos_identidad(self.user)['rol'],'Coordinación / Gerencia')

    def test_inventario_y_gestion_humana(self):
        self.grupo('GESTION_INVENTARIO');self.grupo('GESTION_HUMANA')
        self.assertEqual(datos_identidad(self.user)['rol'],'Inventario / Gestión Humana')

    def test_sin_nombre_muestra_la_cuenta(self):
        self.user.first_name='';self.user.last_name=''
        self.assertEqual(datos_identidad(self.user)['nombre'],'facturacion_identidad')

    def test_tecnico_sin_nombre_de_cuenta_utiliza_su_nombre(self):
        self.user.first_name='';self.user.last_name=''
        Tecnico.objects.create(user=self.user,nombre='Andrés Técnico',telefono='1',especialidad='Bombas',valor_hora_diurna=1,valor_hora_nocturna=1)
        datos=datos_identidad(self.user);self.assertEqual(datos['nombre'],'Andrés Técnico');self.assertEqual(datos['rol'],'Técnico')

    def test_cliente_con_grupo_interno_se_identifica_como_cliente(self):
        c=Cliente.objects.create(nombre='Unidad',tipo_contrato='SIN_CONTRATO')
        UsuarioCliente.objects.create(user=self.user,cliente=c);self.grupo('GESTION_FACTURACION')
        self.assertEqual(datos_identidad(self.user)['rol'],'Cliente')

    def test_staff_no_se_presenta_como_superusuario(self):
        self.user.is_staff=True
        self.assertEqual(datos_identidad(self.user)['rol'],'Personal interno')

    def test_nombre_con_html_se_escapa(self):
        self.user.first_name='<script>alert(1)</script>'
        html=self.render();self.assertNotIn('<script>',html);self.assertIn('&lt;script&gt;',html)

    def test_compacto_y_compatible_con_impresion(self):
        html=self.render(compacto=True);self.assertIn('sigob-identidad--compacta',html)
        self.assertIn('@media print',html);self.assertIn('display:none!important',html)

    def test_sin_cambiar_grupos_al_mostrar_cabecera(self):
        self.grupo('GESTION_GERENCIA');antes=list(self.user.groups.values_list('pk',flat=True))
        self.render();self.assertEqual(antes,list(self.user.groups.values_list('pk',flat=True)))
