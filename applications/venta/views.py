# django
from django.http import HttpResponseRedirect, HttpResponse, JsonResponse
from django.shortcuts import render, get_object_or_404
from django.urls import reverse_lazy, reverse
from django.views.generic import (
    View,
    DeleteView,
    ListView
)
from django.views.generic.edit import (
    FormView
)
from django.db.models import F
from django.db import transaction
from django.contrib import messages
# local
from applications.producto.models import Product
from applications.utils import render_to_pdf
from applications.users.models import User
from applications.users.mixins import VentasPermisoMixin
#
from .models import Sale, SaleDetail, CarShop
from .forms import VentaForm, VentaVoucherForm, CarShopEditForm
from .functions import procesar_venta


from django.db import transaction

class AddCarView(VentasPermisoMixin, FormView):
    template_name = 'venta/index.html'
    form_class = VentaForm
    success_url = '.'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["productos"] = CarShop.objects.productos_en_carrito(user)
        context["total_cobrar"] = CarShop.objects.total_cobrar(user)
        context['form_voucher'] = VentaVoucherForm()
        return context

    @transaction.atomic
    def form_valid(self, form):
        user = self.request.user
        barcode = form.cleaned_data.get('barcode')
        product = form.cleaned_data.get('product')
        count = form.cleaned_data.get('count')

        # 🧩 Caso 1: con código de barras
        if barcode:
            try:
                product_obj = Product.objects.get(barcode=barcode)
            except Product.DoesNotExist:
                messages.error(
                    self.request,
                    f"❌ El código de barras '{barcode}' no corresponde a ningún producto.",
                    extra_tags='danger'
                )
                return HttpResponseRedirect(reverse('venta_app:venta-index'))

        # 🧩 Caso 2: sin código de barras
        # Caso 2: producto seleccionado mediante AJAX
        elif product:
            try:
                product_obj = Product.objects.get(
                    pk=product,
                    barcode__isnull=True,
                    anulate=False
                )

            except Product.DoesNotExist:
                messages.error(
                    self.request,
                    "No se encontró el producto seleccionado.",
                    extra_tags='danger'
                )
                return HttpResponseRedirect(
                    reverse('venta_app:venta-index')
                )

        # 🧾 Agregar o actualizar producto en el carrito del usuario
        barcode_value = product_obj.barcode or None

        obj, created = CarShop.objects.get_or_create(
            user=user,
            product=product_obj,
            defaults={'count': count, 'barcode': barcode_value}
        )

        if not created:
            CarShop.objects.filter(pk=obj.pk).update(
                count=F('count') + count
            )

        return super().form_valid(form)


    
class CarShopAddView(VentasPermisoMixin, View):
    """ aumenta en 1 la cantidad en un carshop """

    def post(self, request, *args, **kwargs):
        pk = self.kwargs.get('pk')

        updated = CarShop.objects.filter(id=pk).update(count=F('count') + 1)

        if not updated:
            messages.error(request, "Producto no encontrado en el carrito.")

        return HttpResponseRedirect(reverse('venta_app:venta-index'))

class CarShopUpdateView(VentasPermisoMixin, View):
    """ quita en 1 la cantidad en un carshop """

    def post(self, request, *args, **kwargs):
        car = CarShop.objects.get(id=self.kwargs['pk'])
        if car.count > 1:
            car.count = car.count - 1
            car.save()
        #
        return HttpResponseRedirect(
            reverse(
                'venta_app:venta-index'
            )
        )
class BuscarProductoView(VentasPermisoMixin, View):

    def get(self, request, *args, **kwargs):
        termino = request.GET.get('q', '').strip()

        if len(termino) < 2:
            return JsonResponse({'productos': []})

        productos = Product.objects.filter(
            barcode__isnull=True,
            anulate=False,
            name__icontains=termino
        ).order_by('name')[:10]

        resultados = [
            {
                'id': producto.id,
                'name': producto.name,
                'price': str(producto.sale_price),
            }
            for producto in productos
        ]

        return JsonResponse({'productos': resultados})

class CarShopEditView(VentasPermisoMixin, View):

    def post(self, request, *args, **kwargs):

        car = get_object_or_404(
            CarShop,
            pk=self.kwargs['pk'],
            user=request.user
        )

        form = CarShopEditForm(request.POST)

        if form.is_valid():
            car.count = form.cleaned_data['count']
            car.save(update_fields=['count'])

            messages.success(
                request,
                'Cantidad actualizada correctamente.'
            )
        else:
            messages.error(
                request,
                'Ingrese una cantidad válida.'
            )

        return HttpResponseRedirect(
            reverse('venta_app:venta-index')
        )

class CarShopDeleteView(VentasPermisoMixin, DeleteView):
    model = CarShop
    success_url = reverse_lazy('venta_app:venta-index')

    def get_queryset(self):
        # Evita que un usuario borre productos del carrito de otro
        return CarShop.objects.filter(user=self.request.user)



class CarShopDeleteAll(VentasPermisoMixin, View):

    def post(self, request, *args, **kwargs):
        CarShop.objects.limpiar_carrito(request.user)
        return HttpResponseRedirect(reverse('venta_app:venta-index'))



from django.db import DatabaseError

class ProcesoVentaSimpleView(VentasPermisoMixin, View):
    def post(self, request, *args, **kwargs):
        try:
            venta = procesar_venta(
                user=request.user,
                type_invoce=Sale.SIN_COMPROBANTE,
                type_payment=Sale.CASH,
            )
        except ValueError as e:
            messages.error(request, str(e), extra_tags='danger')
            return HttpResponseRedirect(reverse('venta_app:venta-index'))
        except DatabaseError:
            messages.warning(request, "Otro usuario está procesando productos. Intenta nuevamente.", extra_tags='warning')
            return HttpResponseRedirect(reverse('venta_app:venta-index'))
        except Exception as e:
            messages.error(request, f"Error inesperado: {e}", extra_tags='danger')
            return HttpResponseRedirect(reverse('venta_app:venta-index'))

        if not venta:
            messages.warning(request, "No hay productos en el carrito.", extra_tags='warning')
        else:
            messages.success(request, "✔️ Venta procesada correctamente.", extra_tags='success')

        return HttpResponseRedirect(reverse('venta_app:venta-index'))
    
class ProcesoVentaVoucherView(VentasPermisoMixin, FormView):
    form_class  = VentaVoucherForm
    success_url = '.'

    @transaction.atomic
    def form_valid(self, form):
        user = self.request.user
        type_payment = form.cleaned_data['type_payment']
        type_invoce = form.cleaned_data['type_invoce']
        try:
            venta = procesar_venta(
                user=user,
                type_invoce=type_invoce,
                type_payment=type_payment
            )
        except ValueError as e:
            messages.error(self.request, str(e), extra_tags='danger')
            return HttpResponseRedirect(reverse('venta_app:venta-index'))
        except DatabaseError:
            messages.warning(self.request, "Otro usuario está procesando productos. Intenta nuevamente.", extra_tags='warning')
            return HttpResponseRedirect(reverse('venta_app:venta-index'))
        except Exception as e:
            messages.error(self.request, f"Error inesperado: {e}", extra_tags='danger')
            return HttpResponseRedirect(reverse('venta_app:venta-index'))

        if venta:
            return HttpResponseRedirect(reverse('venta_app:venta-voucher_html', kwargs={'pk': venta.pk}))

        messages.error(self.request, "No se pudo procesar la venta.", extra_tags='danger')
        return HttpResponseRedirect(reverse('venta_app:venta-index'))

class VentaVoucherHtml(VentasPermisoMixin, View):
    """Renderiza el voucher como HTML para impresión directa vía window.print()."""

    def get(self, request, *args, **kwargs):
        venta = Sale.objects.get(id=self.kwargs['pk'])
        detalles = SaleDetail.objects.filter(sale__id=self.kwargs['pk'])

        for detalle in detalles:
            detalle.subtotal = detalle.count * detalle.price_sale

        data = {
            'venta': venta,
            'detalle_productos': detalles,
        }
        return render(request, 'venta/voucher.html', data)

class PruebaColumnasView(VentasPermisoMixin, View):
    """
    Página independiente para probar la impresión
    de columnas en la impresora iMin.
    """

    def get(self, request, *args, **kwargs):
        return render(request, 'venta/prueba_columnas.html')

class VentaVoucherIminTest(VentasPermisoMixin, View):
    """
    Página experimental para probar la impresión
    mediante el sistema Web Print de iMin.
    """

    def get(self, request, *args, **kwargs):
        return render(
            request,
            'venta/voucher_imin_test.html'
        )

class VentaVoucherPdf(VentasPermisoMixin, View):
    
    def get(self, request, *args, **kwargs):
        venta = Sale.objects.get(id=self.kwargs['pk'])
        detalles = SaleDetail.objects.filter(sale__id=self.kwargs['pk'])

        # Agregar subtotal a cada item
        for detalle in detalles:
            detalle.subtotal = detalle.count * detalle.price_sale

        data = {
            'venta': venta,
            'detalle_productos': detalles,
        }
        pdf = render_to_pdf('venta/voucher.html', data)

        # 👇 Aquí se aplica la cabecera inline
        return HttpResponse(
            pdf,
            content_type='application/pdf',
            headers={'Content-Disposition': 'inline; filename="voucher.pdf"'}
        )

    

class SaleListView(VentasPermisoMixin, ListView):
    template_name = 'venta/ventas.html'
    context_object_name = "ventas" 

    def get_queryset(self):
        return Sale.objects.ventas_no_cerradas()



class SaleDeleteView(VentasPermisoMixin, DeleteView):
    template_name = "venta/delete.html"
    model = Sale
    success_url = reverse_lazy('venta_app:venta-index')

    def form_valid(self, form):
        self.object = self.get_object()

        if self.object.anulate:
            messages.error(
                self.request,
                "La venta ya fue anulada."
            )
            return HttpResponseRedirect(
                self.get_success_url()
            )

        self.object.anulate = True
        self.object.save(update_fields=['anulate'])

        
        SaleDetail.objects.restablecer_stock_num_ventas(
            self.object.id
        )

        return HttpResponseRedirect(
            self.get_success_url()
        )

    


