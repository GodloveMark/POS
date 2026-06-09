from pickle import FALSE
from django.shortcuts import redirect, render
from django.http import HttpResponse
from django.http import JsonResponse
from posApp.models import Category, Product, Sales, SalesItem
from django.db.models import Count, Sum
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, get_object_or_404
import json, sys
from datetime import date, datetime
from django.http import HttpResponse
from django.contrib import messages
from django.utils.timezone import now
from django.db import transaction
from .models import Sales, SalesItem, Product, Customer, Supplier, Category, Store, StockEntry
import json
import sys
from django.db.models import Sum, F, ExpressionWrapper, DecimalField
from django.views.decorators.http import require_POST
from django.db import models
from decimal import Decimal
import openpyxl
from decimal import Decimal
from django.http import HttpResponse
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter



def cashier_only(view_func):
    def wrapper(request, *args, **kwargs):
        if request.user.role != "cashier":
            return redirect("/")  # redirect admin/manager back home
        return view_func(request, *args, **kwargs)
    return wrapper

def admin_manager_only(view_func):
    def wrapper(request, *args, **kwargs):
        if request.user.role not in ["admin", "manager"]:
            return redirect("/pos/")
        return view_func(request, *args, **kwargs)
    return wrapper

def admin_only(view_func):
    def wrapper(request, *args, **kwargs):
        if request.user.role not in ["admin"]:
            return redirect("/pos/")
        return view_func(request, *args, **kwargs)
    return wrapper


@admin_only
def extend_store_subscription(request, store_id):

    store = Store.objects.get(id=store_id)

    days = int(request.POST.get('days'))

    if store.activation_end:
        store.activation_end += timedelta(days=days)
    else:
        store.activation_end = timezone.now() + timedelta(days=days)

    store.save()

    messages.success(request, "Store subscription extended.")

    return redirect('admin_dashboard')



# Login
#def login_user(request):
#    logout(request)
#    resp = {"status": "failed", "msg": ""}
#
#    if request.method == "POST":
#        username = request.POST.get('username')
#        password = request.POST.get('password')
#
#        if not username or not password:
#            resp['msg'] = "Username and password are required."
#            return HttpResponse(json.dumps(resp), content_type='application/json')
#
#        user = authenticate(username=username, password=password)
#
#        if user is not None:
#            if user.is_active:
#                login(request, user)
#                resp['status'] = 'success'
#                resp['role'] = user.role  # Add role info
#                resp['username'] = user.username
#                # You can also add store info if needed
#                if hasattr(user, 'owned_stores'):
#                    stores = user.owned_stores.all()
#                    resp['stores'] = [store.name for store in stores]
#            else:
#                resp['msg'] = "User account is inactive."
#        else:
#            resp['msg'] = "Incorrect username or password."
#
#    else:
#        resp['msg'] = "Invalid request method."
#
#    return HttpResponse(json.dumps(resp), content_type='application/json')

from django.utils import timezone

def login_user(request):
    logout(request)
    resp = {"status": "failed", "msg": ""}

    if request.method == "POST":
        username = request.POST.get('username')
        password = request.POST.get('password')

        if not username or not password:
            resp['msg'] = "Username and password are required."
            return HttpResponse(json.dumps(resp), content_type='application/json')

        user = authenticate(username=username, password=password)

        if user is not None:

            if not user.is_active:
                resp['msg'] = "User account is inactive."
                return HttpResponse(json.dumps(resp), content_type='application/json')

            # ADMIN bypass
            if user.role != "admin":

                store = user.stores.first() or user.owned_stores.first()

                if store:

                    if store.is_expired():
                        resp['msg'] = "Store subscription expired. Contact administrator."
                        return HttpResponse(json.dumps(resp), content_type='application/json')

                    remaining = store.days_remaining()

                    if remaining is not None and remaining <= 3:
                        resp['warning'] = f"Subscription expires in {remaining} day(s)."

            login(request, user)

            resp['status'] = 'success'
            resp['role'] = user.role
            resp['username'] = user.username

            if user.role == 'admin':
                resp['redirect_url'] = '/system-admin/dashboard/'
            elif user.role == 'manager':
                resp['redirect_url'] = '/'
            elif user.role == 'cashier':
                resp['redirect_url'] = '/pos'
            else:
                resp['redirect_url'] = '/'

            if hasattr(user, 'owned_stores'):
                stores = user.owned_stores.all()
                resp['stores'] = [store.name for store in stores]

        else:
            resp['msg'] = "Incorrect username or password."

    else:
        resp['msg'] = "Invalid request method."

    return HttpResponse(json.dumps(resp), content_type='application/json')


#Logout
def logoutuser(request):
    logout(request)
    return redirect('/')

# Create your views here.
from datetime import datetime, timedelta
from django.db.models import Sum, Count, Q
from django.utils import timezone
from calendar import monthrange
from django.db.models.functions import Coalesce

@login_required
def home(request):
    now = timezone.now()
    current_year = now.year
    current_month = now.month
    current_day = now.day

    stores = Store.objects.filter(owner=request.user)

    # ---------------- BASIC COUNTS ----------------
    categories = Category.objects.filter(store__in=stores).count()
    product_count = Product.objects.filter(store__in=stores).count()

    # Get toggle option (default = include tax)
    tax_mode = request.GET.get('tax', 'include')

    # ---------------- TODAY SALES ----------------
    # ---------------- TODAY SALES ----------------
    today_sales_qs = Sales.objects.filter(
        store__in=stores,
        date_added__year=current_year,
        date_added__month=current_month,
        date_added__day=current_day
    )
    
    transaction = today_sales_qs.count()
    
    # Get totals first
    totals = today_sales_qs.aggregate(
        total_with_tax=Sum('grand_total'),
        total_tax=Sum('tax_amount')
    )
    
    total_with_tax = totals['total_with_tax'] or 0
    total_tax = totals['total_tax'] or 0
    
    # Apply toggle
    if tax_mode == 'exclude':
        total_sales = total_with_tax - total_tax
    else:
        total_sales = total_with_tax

    # ---------------- OUT OF STOCK ----------------
    out_of_stock = Product.objects.filter(
    store__in=stores
).annotate(
    total_remaining_quantity=Coalesce(
        Sum("stock_entries__remaining_quantity"),
        0
    )
).filter(
    total_remaining_quantity__lte=0
)

    # ---------------- EXPIRING SOON (30 DAYS) ----------------
    expiring_soon = Product.objects.filter(
        store__in=stores,
        expiry_date__isnull=False,
        expiry_date__lte=now.date() + timedelta(days=30)
    )

    # ---------------- TOP SELLING PRODUCTS ----------------
    top_products = SalesItem.objects.filter(
        sale__store__in=stores
    ).values(
        'product__name'
    ).annotate(
        total_sold=Sum('qty')
    ).order_by('-total_sold')[:10]

    # ---------------- SLOW MOVING (LAST 30 DAYS) ----------------
    last_30_days = now - timedelta(days=30)

    slow_movers = Product.objects.filter(store__in=stores).annotate(
        sold_last_30=Sum(
            'salesitem__qty',
            filter=Q(salesitem__sale__date_added__gte=last_30_days)
        )
    ).order_by('sold_last_30')[:10]

    # ---------------- MONTHLY SALES TREND ----------------
    monthly_sales = []
    month_labels = []

    for m in range(1, 13):
        total = Sales.objects.filter(
            store__in=stores,
            date_added__year=current_year,
            date_added__month=m
        ).aggregate(total=Sum('grand_total'))['total'] or 0

        monthly_sales.append(float(total))
        month_labels.append(datetime(current_year, m, 1).strftime('%b'))

    context = {
        'page_title': 'Smart Dashboard',
        'categories': categories,
        'product_count': product_count,
        'transaction': transaction,
        'total_sales': total_sales,
        'out_of_stock': out_of_stock,
        'expiring_soon': expiring_soon,
        'top_products': list(top_products),
        'slow_movers': slow_movers,
        'monthly_sales': monthly_sales,
        'month_labels': month_labels,
        'tax_mode': tax_mode,
    }

    return render(request, 'posApp/home.html', context)


def about(request):
    context = {
        'page_title':'About',
    }
    return render(request, 'posApp/about.html',context)

#Categories
@admin_manager_only
def category(request):
    stores = Store.objects.filter(owner=request.user)

    category_list = Category.objects.filter(store__in=stores)
    # category_list = {}
    context = {
        'page_title':'Category List',
        'category':category_list,
    }
    return render(request, 'posApp/category.html',context)

#@login_required
@admin_manager_only
def manage_category(request):
    category = {}

    # Show all stores for admin, or only the assigned one for managers
   # if request.user.role == 'admin':
   #     stores = Store.objects.all()
   # elif hasattr(request.user, 'store') and request.user.store:
    stores = Store.objects.filter(owner=request.user)
   # else:
   #     stores = Store.objects.none()  # Or maybe redirect or show message

    if request.method == 'GET':
        id = request.GET.get('id', '')
        if id.isnumeric() and int(id) > 0:
            category = Category.objects.filter(id=id).first()

    context = {
        'category': category,
        'stores': stores,
    }
    return render(request, 'posApp/manage_category.html', context)



#@login_required
@admin_manager_only
def save_category(request):
    data = request.POST
    resp = {'status': 'failed'}
    try:
        # Get the store instance
        store_id = data.get('store_id')
        store = Store.objects.get(id=store_id)

        if data['id'].isnumeric() and int(data['id']) > 0:
            # Update existing category
            Category.objects.filter(id=data['id']).update(
                name=data['name'],
                description=data['description'],
                status=data['status'],
                store=store
            )
        else:
            # Create new category
            new_category = Category(
                name=data['name'],
                description=data['description'],
                status=data['status'],
                store=store
            )
            new_category.save()

        resp['status'] = 'success'
        messages.success(request, 'Category successfully saved.')

    except Exception as e:
        resp['status'] = 'failed'
        resp['error'] = str(e)
        print("Error saving category:", e)

    return HttpResponse(json.dumps(resp), content_type="application/json")

#@login_required
@admin_manager_only
def delete_category(request):
    data =  request.POST
    resp = {'status':''}
    try:
        Category.objects.filter(id = data['id']).delete()
        resp['status'] = 'success'
        messages.success(request, 'Category Successfully deleted.')
    except:
        resp['status'] = 'failed'
    return HttpResponse(json.dumps(resp), content_type="application/json")


#   UNITS
from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from .models import Unit, Store

@login_required
@admin_manager_only
def unit_page(request):
    user = request.user

    # Admins: See all stores & their units
    if user.is_superuser:
        units = Unit.objects.select_related("store").all()
        stores = Store.objects.all()

    else:
        # Normal users: Only see units belonging to their store
        store = Store.objects.filter(owner=user).first()

        if store:
            units = Unit.objects.filter(store=store)
            stores = Store.objects.filter(id=store.id)
        else:
            units = Unit.objects.none()
            stores = Store.objects.none()

    return render(request, "posApp/unit.html", {
        "units": units,
        "stores": stores
    })


def manage_unit(request):
    """Modal form for create/edit"""
    unit = None
    if request.GET.get("id"):
        unit = get_object_or_404(Unit, pk=request.GET["id"])

    stores = Store.objects.filter(owner=request.user)
    return render(request, "posApp/manage_unit.html", {"unit": unit, "stores": stores})


def save_unit(request):
    """Save new or edit existing"""
    data = request.POST
    unit_id = data.get("id")

    if unit_id and unit_id != "0":
        unit = get_object_or_404(Unit, pk=unit_id)
    else:
        unit = Unit()

    try:
        store = Store.objects.get(pk=data.get("store_id"))
        unit.store = store
        unit.name = data.get("name")
        unit.short_name = data.get("short_name")
        unit.status = int(data.get("status"))
        unit.save()
        return JsonResponse({"status": "success"})
    except Store.DoesNotExist:
        return JsonResponse({"status": "failed", "msg": "Invalid store"})
    except Exception as e:
        return JsonResponse({"status": "failed", "msg": str(e)})


def delete_unit(request):
    """Delete a unit"""
    try:
        unit = get_object_or_404(Unit, pk=request.POST.get("id"))
        unit.delete()
        return JsonResponse({"status": "success"})
    except Exception as e:
        return JsonResponse({"status": "failed", "msg": str(e)})



# Product
@login_required
@admin_manager_only
def product_list_view(request):
    stores = Store.objects.filter(owner=request.user)

    product_list = Product.objects.filter(store__in=stores).annotate(
        total_remaining_quantity=Sum('stock_entries__remaining_quantity')
    )

    low_stock_products = product_list.filter(
        total_remaining_quantity__lte=F('low_stock_threshold')
    )


    context = {
        'page_title': 'Product List',
        'products': product_list,
        'low_stock_products': low_stock_products,
    }
    return render(request, 'posApp/products.html', context)


@login_required
@admin_manager_only
def manage_Product(request):
    product = {}
    stores = Store.objects.filter(owner=request.user)
    store = stores.first()

    settings = StoreSettings.objects.filter(store=store).first()

    categories = Category.objects.filter(store__in=stores).all()
    units = Unit.objects.filter(store__in=stores).all()
    if request.method == 'GET':
        data =  request.GET
        id = ''
        if 'id' in data:
            id= data['id']
        if id.isnumeric() and int(id) > 0:
            product = Product.objects.filter(id=id).first()

    context = {
        'product' : product,
        'categories' : categories,
        'stores' : stores,
        'units': units,
        'settings': settings,
    }
    return render(request, 'posApp/manage_product.html',context)

def test(request):
    categories = Category.objects.all()
    context = {
        'categories' : categories
    }
    return render(request, 'posApp/test.html',context)

from datetime import datetime
import uuid


def generate_product_code():
    return f"PRD-{uuid.uuid4().hex[:8].upper()}"  # Example: PRD-5F3A2B1C
#def save_product(request):
#    data = request.POST
#    resp = {'status': 'failed'}
#    product_id = data.get('id', '').strip()
#
#    # --- Validate store ---
#    try:
#        store = Store.objects.get(id=data.get('store_id'))
#    except Store.DoesNotExist:
#        resp['msg'] = "Invalid store selected."
#        return HttpResponse(json.dumps(resp), content_type="application/json")
#
#    # --- Validate related models ---
#    category = Category.objects.filter(id=data.get('category_id')).first()
#    unit = Unit.objects.filter(id=data.get('unit')).first()
#
#    if not category:
#        resp['msg'] = "Invalid category."
#        return HttpResponse(json.dumps(resp), content_type="application/json")
#
#    if not unit:
#        resp['msg'] = "Invalid unit selected."
#        return HttpResponse(json.dumps(resp), content_type="application/json")
#
#    # --- Fix expiration date ---
#    expiration_date = data.get('expiration_date')
#    exp_date = None
#    if expiration_date:
#        try:
#            exp_date = datetime.strptime(expiration_date, "%Y-%m-%d").date()
#        except ValueError:
#            resp['msg'] = "Invalid expiration date format."
#            return HttpResponse(json.dumps(resp), content_type="application/json")
#
#    try:
#        quantity = int(data.get('stock', 0))
#        cost_price = Decimal(str(data.get('cost_price', 0)))
#        price = Decimal(str(data.get('price', 0)))
#
#        if quantity < 0:
#            resp['msg'] = "Quantity cannot be negative."
#            return HttpResponse(json.dumps(resp), content_type="application/json")
#
#    except (ValueError, Decimal.InvalidOperation):
#        resp['msg'] = "Invalid numeric value."
#        return HttpResponse(json.dumps(resp), content_type="application/json")
#
#    try:
#        # =======================================
#        # UPDATE PRODUCT
#        # =======================================
#        if product_id.isnumeric() and int(product_id) > 0:
#            try:
#                product = Product.objects.get(id=product_id)
#            except Product.DoesNotExist:
#                resp['msg'] = "Product not found."
#                return HttpResponse(json.dumps(resp), content_type="application/json")
#
#            # Optional: prevent updating a product from another store
#            if product.store != store:
#                resp['msg'] = "You cannot update product of another store."
#                return HttpResponse(json.dumps(resp), content_type="application/json")
#
#            # Update product fields
#            product.category = category
#            product.store = store
#            product.unit = unit
#            product.name = data['name']
#            product.description = data['description']
#            product.quantity = quantity
#            product.cost_price = cost_price
#            product.price = price
#            product.status = data['status']
#            product.expiry_date = exp_date
#            product.save()
#
#        # =======================================
#        # CREATE NEW PRODUCT
#        # =======================================
#        else:
#            # Validate duplicate product names per store
#            if Product.objects.filter(store=store, name=data['name']).exists():
#                resp['msg'] = "A product with this name already exists in this store."
#                return HttpResponse(json.dumps(resp), content_type="application/json")
#
#            # Generate unique product code
#            code = generate_product_code()
#            while Product.objects.filter(code=code).exists():
#                code = generate_product_code()
#
#            # Create the product
#            product = Product.objects.create(
#                code=code,
#                category=category,
#                store=store,
#                unit=unit,
#                name=data['name'],
#                description=data['description'],
#                quantity=quantity,
#                cost_price=cost_price,
#                price=price,
#                status=data['status'],
#                expiry_date=exp_date
#            )
#
#            # Create stock entry ONLY if quantity > 0
#            if quantity > 0:
#                StockEntry.objects.create(
#                    product=product,
#                    store=store,
#                    quantity=quantity,
#                    remaining_quantity=quantity,
#                    cost_price=cost_price,
#                    date_received=timezone.now().date()
#                )
#
#        resp['status'] = 'success'
#        messages.success(request, "Product saved successfully.")
#
#    except Exception as e:
#        resp['status'] = 'failed'
#        resp['msg'] = str(e)
#
#    return HttpResponse(json.dumps(resp), content_type="application/json")

from decimal import Decimal, InvalidOperation
from django.http import JsonResponse
from django.utils import timezone
from datetime import datetime


def save_product(request):
    data = request.POST
    resp = {"status": "failed"}

    product_id = data.get("id", "").strip()

    try:
        store = Store.objects.get(id=data.get("store_id"))
    except Store.DoesNotExist:
        return JsonResponse({"status": "failed", "msg": "Invalid store selected."})

    settings = store.settings  # ⭐ IMPORTANT

    # =========================================
    # FEATURE-BASED VALIDATION
    # =========================================

    category = None
    unit = None
    exp_date = None

    # ---------- Category ----------
    if settings.enable_categories:
        category = Category.objects.filter(
            id=data.get("category_id"), store=store
        ).first()

        if not category:
            return JsonResponse({"status": "failed", "msg": "Invalid category."})

    # ---------- Unit ----------
    if settings.enable_units:
        unit = Unit.objects.filter(
            id=data.get("unit"), store=store
        ).first()

        if not unit:
            return JsonResponse({"status": "failed", "msg": "Invalid unit selected."})

    # ---------- Expiry ----------
    if settings.enable_expiry:
        expiration_date = data.get("expiration_date")
        if expiration_date:
            try:
                exp_date = datetime.strptime(expiration_date, "%Y-%m-%d").date()
            except ValueError:
                return JsonResponse({"status": "failed", "msg": "Invalid expiration date format."})

    # =========================================
    # Numeric validation
    # =========================================
    try:
        quantity = int(data.get("stock", 0))
        cost_price = Decimal(str(data.get("cost_price", 0)))
        price = Decimal(str(data.get("price", 0)))

        if quantity < 0:
            return JsonResponse({"status": "failed", "msg": "Quantity cannot be negative."})

    except (ValueError, InvalidOperation):
        return JsonResponse({"status": "failed", "msg": "Invalid numeric value."})

    try:

        # =========================================
        # UPDATE PRODUCT
        # =========================================
        if product_id.isnumeric() and int(product_id) > 0:

            product = Product.objects.filter(id=product_id, store=store).first()
            if not product:
                return JsonResponse({"status": "failed", "msg": "Product not found."})

            product.category = category
            product.unit = unit
            product.expiry_date = exp_date
            product.name = data.get("name")
            product.description = data.get("description")
            product.quantity = quantity
            product.cost_price = cost_price
            product.price = price
            product.status = data.get("status")

            product.save()

        # =========================================
        # CREATE PRODUCT
        # =========================================
        else:

            if Product.objects.filter(store=store, name=data.get("name")).exists():
                return JsonResponse({
                    "status": "failed",
                    "msg": "A product with this name already exists in this store."
                })

            # unique code per store
            code = generate_product_code()
            while Product.objects.filter(store=store, code=code).exists():
                code = generate_product_code()

            product = Product.objects.create(
                code=code,
                store=store,
                category=category,
                unit=unit,
                name=data.get("name"),
                description=data.get("description"),
                quantity=quantity,
                cost_price=cost_price,
                price=price,
                status=data.get("status"),
                expiry_date=exp_date
            )

            # FIFO stock entry
            if quantity > 0:
                StockEntry.objects.create(
                    product=product,
                    store=store,
                    quantity=quantity,
                    remaining_quantity=quantity,
                    cost_price=cost_price,
                    date_received=timezone.now().date()
                )

        messages.success(request, "Product saved successfully.")
        return JsonResponse({"status": "success"})

    except Exception as e:
        return JsonResponse({"status": "failed", "msg": str(e)})



def deduct_stock_fifo(product, quantity_needed):
    stock_entries = StockEntry.objects.filter(
        product=product,
        remaining_quantity__gt=0
    ).order_by('date_received')

    remaining_qty = quantity_needed

    for entry in stock_entries:
        if remaining_qty <= 0:
            break

        deduct_qty = min(remaining_qty, entry.remaining_quantity)
        entry.remaining_quantity -= deduct_qty
        entry.save()

        # You can log or track which entry fulfilled which quantity
        remaining_qty -= deduct_qty

    if remaining_qty > 0:
        raise ValueError("Not enough stock available to fulfill the request.")

@login_required
@admin_manager_only
def delete_product(request):
    try:
        product = Product.objects.get(id=request.POST['id'])
        product.delete()
        return JsonResponse({'status': 'success'})
    except Exception as e:
        print("DELETE ERROR:", e)
        traceback.print_exc()
        return JsonResponse({'status': 'failed', 'error': str(e)})

@login_required
def pos(request):
    user = request.user

    # ---------------- DETERMINE STORES ----------------
    if user.role in ["admin", "manager"]:
        stores = user.owned_stores.all()
    elif user.role == "cashier":
        stores = user.stores.all()
    else:
        stores = Store.objects.none()

    if not stores.exists():
        return render(request, "posApp/pos.html", {
            "products": [],
            "product_json": "[]",
            "msg": "You are not assigned to any store."
        })

    # ✅ pick ONE store (important!)
    current_store = stores.first()

    # ---------------- STORE SETTINGS ----------------
    config = StoreSettings.objects.filter(store=current_store).first()

    # ---------------- PRODUCTS ----------------
    products = Product.objects.filter(
        store=current_store
    ).annotate(
        total_remaining_quantity=Sum("stock_entries__remaining_quantity")
    )

    product_json = json.dumps([
        {
            "id": p.id,
            "name": p.name,
            "price": float(p.price),
            "stock": float(p.total_remaining_quantity or 0)
        } for p in products
    ])

    return render(request, "posApp/pos.html", {
        "products": products,
        "product_json": product_json,
        "allow_price_override": config.allow_price_override if config else False
    })
 

@login_required
def checkout_modal(request):
    grand_total = 0
    if 'grand_total' in request.GET:
        grand_total = request.GET['grand_total']
    context = {
        'grand_total' : grand_total,
    }
    return render(request, 'posApp/checkout.html',context)




from decimal import Decimal
from datetime import datetime
from django.db.models import Sum, F
from django.http import JsonResponse
from .models import Product, Sales, SalesItem, StockEntry, Store, Customer
from .fractions import FRACTIONS


@login_required
@require_POST
@transaction.atomic
def save_pos(request):
    try:
        # --- Get posted data ---
        product_ids = request.POST.getlist('product_id[]')
        qtys = request.POST.getlist('qty[]')
        fractions = request.POST.getlist('fraction[]')  # 🔥 NEW
        tendered_amount = Decimal(request.POST.get('tendered_amount', '0'))
        amount_paid = Decimal(request.POST.get('amount_paid', '0'))
        is_credit = request.POST.get('is_credit') == 'true'
        customer_id = request.POST.get('customer_id')
        due_date = request.POST.get('due_date')
        prices = request.POST.getlist('price[]')

        user = request.user
        
        

         

        # --- Identify user store ---
        if user.role == "cashier":
            current_store = user.stores.first()
        else:
            current_store = Store.objects.filter(owner=user).first()

        if not current_store:
            return JsonResponse({'status': 'failed', 'msg': 'No store assigned to this user.'})

        if not product_ids:
            return JsonResponse({'status': 'failed', 'msg': 'No products selected.'})


        settings = getattr(current_store, 'settings', None)
        allow_override = settings.allow_price_override if settings else False

        print("STEP 1: Request received")
        # --- Build cart with validation ---
        cart_items = []
        sub_total = Decimal('0.00')

        for idx, pid in enumerate(product_ids):
            product = Product.objects.filter(id=pid, store=current_store).first()
            if not product:
                raise ValueError(f"Product ID {pid} does not belong to your store.")

            qty_units = Decimal(qtys[idx])
            if qty_units <= 0:
                raise ValueError(f"Invalid quantity for product {product.name}.")

            fraction_key = fractions[idx] if idx < len(fractions) else "1"
            fraction_value = FRACTIONS.get(fraction_key)

            if not fraction_value:
                raise ValueError(f"Invalid fraction selected for {product.name}.")

            # 🔥 ACTUAL quantity in base unit (kg / ltr)
            actual_qty = qty_units * fraction_value

           # price = Decimal(product.price)  # price per 1kg / 1ltr
            system_price = Decimal(product.price)

            # SAFE price extraction
            try:
                raw_price = prices[idx]
                input_price = Decimal(raw_price) if raw_price else system_price
            except (IndexError, ValueError, TypeError):
                input_price = system_price
            
            # APPLY RULES 
            if not allow_override: 
                price = system_price
            else:
                if input_price <= 0:
                    raise ValueError(f"Invalid price for {product.name}")
            
                if hasattr(product, "cost_price") and product.cost_price:
                    if input_price < product.cost_price:
                        raise ValueError(f"Price for {product.name} cannot be below cost price")
            
                price = input_price

            cart_items.append({
                'product': product,
                'qty': actual_qty,
                'price': price,
            })

            sub_total += price * actual_qty
        print("STEP 2: Request received")
        # --- Calculate totals ---
        tax_rate = Decimal('0.18')
        tax_amount = sub_total * tax_rate
        grand_total = sub_total + tax_amount
        tendered = amount_paid if is_credit else tendered_amount
        amount_change = Decimal('0.00') if is_credit else tendered - grand_total

        # --- Customer handling ---
        customer = Customer.objects.filter(id=customer_id).first() if customer_id else None
        parsed_due_date = (
            datetime.strptime(due_date, "%Y-%m-%d").date()
            if due_date and is_credit else None
        )
        print("STEP 3: Request received")
        # --- Save Sale ---
        sale = Sales.objects.create(
            store=current_store,
            user=user,
            cashier=user,
            sub_total=sub_total,
            tax=tax_rate,
            tax_amount=tax_amount,
            grand_total=grand_total,
            tendered_amount=tendered,
            amount_change=amount_change,
            is_credit=is_credit,
            customer=customer,
            due_date=parsed_due_date,
            amount_paid=tendered if is_credit else tendered_amount
        )

        print("STEP 4: Request received")
        # --- Save Sale Items + FIFO Stock ---
        for item in cart_items:
            product = item['product']
            qty_to_deduct = item['qty']
            price = item['price']

            # Save SaleItem
            SalesItem.objects.create(
                sale=sale,
                product=product,
                qty=qty_to_deduct,
                price=price,
                unit=product.unit
            )

            original_qty = qty_to_deduct

            # FIFO stock deduction
            stock_entries = StockEntry.objects.select_for_update().filter(
                product=product,
                store=current_store,
                remaining_quantity__gt=0
            ).order_by('date_received')

            for entry in stock_entries:
                if qty_to_deduct <= 0:
                    break 

                deduct = min(entry.remaining_quantity, qty_to_deduct)
                entry.remaining_quantity -= deduct
                entry.save()
                qty_to_deduct -= deduct

            if qty_to_deduct > 0:
                raise ValueError(f"Insufficient stock for {product.name}.")

            # Stock ledger
            StockMovement.objects.create(
                product=product,
                store=current_store,
                movement_type="SALE",
                quantity=-original_qty,
                reference=f"SALE-{sale.id}",
                created_by=user
            )
            print("STEP 5: Request received")
            # Update cached stock
            new_stock = StockEntry.objects.filter(
                product=product,
                store=current_store
            ).aggregate(total=Sum('remaining_quantity'))['total'] or 0

            product.quantity = new_stock
            product.save()
            print("STEP 6: Request received")

        return JsonResponse({'status': 'success', 'sale_id': sale.id})

    except Exception as e:
        return JsonResponse({'status': 'failed', 'msg': str(e)})



@login_required
@admin_manager_only
def salesList(request):
    stores = Store.objects.filter(owner=request.user)

    sales = Sales.objects.filter(store__in=stores)
    sale_data = []

    for sale in sales:
        data = {}

        # Copy regular fields
        for field in sale._meta.get_fields(include_parents=False):
            if field.related_model is None:
                data[field.name] = getattr(sale, field.name)

        # Add sale items
        items = SalesItem.objects.filter(sale_id=sale).all()
        data['items'] = items
        data['item_count'] = len(items)

        # --- Compute grand total without tax safely ---
        # Ensure we are working with numbers, not strings
        grand_total = float(data.get('grand_total', 0))
        tax_amount = float(data.get('tax_amount', 0) or 0)  # handle None

        data['grand_total_without_tax'] = format(grand_total - tax_amount, '.2f')

        # Format tax amount for display
        data['tax_amount'] = format(tax_amount, '.2f')

        sale_data.append(data)

    context = {
        'page_title': 'Sales Transactions',
        'sale_data': sale_data,
    }
    return render(request, 'posApp/sales.html', context)

from django.views.decorators.clickjacking import xframe_options_exempt

@login_required
#@xframe_options_exempt
def receipt(request):
    id = request.GET.get('id')
    sales = Sales.objects.filter(id=id).first()

    store = sales.store  

    settings = StoreSettings.objects.filter(store=store).first()

    if not sales:
        return HttpResponse("Invalid receipt")

    transaction = {
        "sub_total": sales.sub_total,
        "tax_amount": sales.tax_amount,
        "grand_total": sales.grand_total,
        "tendered": sales.tendered if hasattr(sales, 'tendered') else 0,
        "tax_rate": int(sales.tax_rate * 100) if hasattr(sales, 'tax_rate') else 18,
    }

    item_list = SalesItem.objects.filter(sale_id=sales)

    context = {
        "transaction": transaction,
        "SalesItem": item_list,
        "store": store,          
        "settings": settings,
         
    }

    return render(request, 'posApp/receipt.html', context)
    # return HttpResponse('')

from django.db import transaction
@login_required
@admin_manager_only
@require_POST
def delete_sale(request):
    resp = {'status': 'failed', 'msg': ''}
    sale_id = request.POST.get('id')

    try:
        with transaction.atomic():
            sale = Sales.objects.filter(id=sale_id).first()

            if not sale:
                resp['msg'] = "Sale not found"
                return HttpResponse(json.dumps(resp), content_type='application/json')

            for item in sale.items.all():
                product = item.product
                qty_to_restore = item.qty

                if not product:
                    continue

                # 🔁 Restore FIFO stock
                stock_entries = product.stock_entries.all().order_by('id')

                for entry in stock_entries:
                    if qty_to_restore <= 0:
                        break

                    # How much was consumed from this entry
                    used = entry.quantity - entry.remaining_quantity

                    if used <= 0:
                        continue

                    restore_qty = min(used, qty_to_restore)
                    entry.remaining_quantity += restore_qty
                    entry.save()

                    qty_to_restore -= restore_qty

                # 🔁 Optional: update product total quantity
                product.quantity += item.qty
                product.save()

                # ❌ Now delete movement logs
                StockMovement.objects.filter(
                    reference=f"SALE-{sale.id}",
                    product=product
                ).delete()

            # Delete sale (cascade deletes items)
            sale.delete()

            resp['status'] = 'success'
            resp['msg'] = "Sale deleted and stock restored."
            messages.success(request, 'Sale deleted and stock restored.')

    except Exception as e:
        resp['msg'] = f"Error: {str(e)}"
        print("Unexpected error:", e)

    return HttpResponse(json.dumps(resp), content_type='application/json')

from django.contrib.auth import get_user_model
User = get_user_model()
#
#def register_user(request):
#    if request.method != "POST":
#        return JsonResponse({"status": "failed", "msg": "Invalid request method."})
#
#    current_user = request.user
#    data = request.POST
#    username = data.get("username")
#    password = data.get("password")
#    role = data.get("role")
#
#    # Validate role based on who is creating
#    if current_user.role == 'admin' and role != 'manager':
#        return JsonResponse({"status": "failed", "msg": "Admin can only create managers."})
#    elif current_user.role == 'manager' and role != 'cashier':
#        return JsonResponse({"status": "failed", "msg": "Manager can only create cashiers."})
#    elif current_user.role == 'cashier':
#        return JsonResponse({"status": "failed", "msg": "Cashiers cannot create users."})
#
#    if User.objects.filter(username=username).exists():
#        return JsonResponse({"status": "failed", "msg": "Username already exists."})
#
#    try:
#        user = User.objects.create_user(username=username, password=password, role=role)
#        user.save()
#        return JsonResponse({"status": "success", "msg": f"{role.capitalize()} account created."})
#    except Exception as e:
#        return JsonResponse({"status": "failed", "msg": str(e)})

from .models import Store, StoreUser, CustomUser
from django.contrib.auth.hashers import make_password

@login_required
@admin_manager_only
def register_user(request):
    if request.method == 'POST':
        username = request.POST['username']
        password = request.POST['password']
        role = request.POST['role']

        # Create user
        user = CustomUser.objects.create(
            username=username,
            password=make_password(password),
            role=role,
            is_active=True
        )

        # Assign store based on who is creating
        if role == 'manager' and request.user.role == 'admin':
            # Admin creates manager and assigns store
            store_id = request.POST.get('store_id')
            store = Store.objects.get(id=store_id)
            StoreUser.objects.create(user=user, store=store)

        elif role == 'cashier' and request.user.role == 'manager':
            # Manager creates cashier, assign to their own store
            manager_store = StoreUser.objects.get(user=request.user).store
            StoreUser.objects.create(user=user, store=manager_store)

        messages.success(request, f"{role.capitalize()} account for '{username}' created successfully.")
        return redirect('manager_dashboard' if request.user.role == 'manager' else 'admin_dashboard')

    # GET request
    stores = Store.objects.all() if request.user.role == 'admin' else None
    return render(request, 'posApp/register_user.html', {'stores': stores})



@login_required
def reset_password(request):
    if request.method != "POST":
        return JsonResponse({"status": "failed", "msg": "Invalid request method."})

    current_user = request.user
    username = request.POST.get("username")
    new_password = request.POST.get("new_password")

    try:
        user = User.objects.get(username=username)

        if current_user.role == 'manager' and user.role != 'cashier':
            return JsonResponse({"status": "failed", "msg": "Managers can only reset cashier passwords."})
        elif current_user.role == 'cashier':
            return JsonResponse({"status": "failed", "msg": "Cashiers cannot reset passwords."})

        user.set_password(new_password)
        user.save()
        return JsonResponse({"status": "success", "msg": "Password updated successfully."})
    except User.DoesNotExist:
        return JsonResponse({"status": "failed", "msg": "User not found."})


from .models import CustomUser, StoreUser
@login_required
def manager_dashboard(request):
    if request.user.role != 'manager':
        return redirect('login_user')  # Or show "Unauthorized" page

    # Get store linked to manager
    try:
        store = StoreUser.objects.get(user=request.user).store
        cashiers = CustomUser.objects.filter(role='cashier', storeuser__store=store)
    except StoreUser.DoesNotExist:
        cashiers = []

    return render(request, 'posApp/manager_dashboard.html', {'cashiers': cashiers})

@login_required
def register_cashier_page(request):
    if request.user.role != 'manager':
        return redirect('login_user')
    return render(request, 'posApp/register_cashier.html')

@login_required
def cashier_pos(request):
    if request.user.role != 'cashier':
        return redirect('login_user')
    Product = Product.objects.filter(status=1)
    return render(request, 'posApp/cashier_pos.html', {'Product': Product})

@login_required
def sales_history(request):
    if request.user.role not in ['cashier', 'manager']:
        return redirect('login_user')
    sales = Sales.objects.order_by('-date_added')[:50]  # limit recent
    return render(request, 'posApp/sales_history.html', {'sales': sales})


#@login_required
#def admin_dashboard(request):
#    if request.user.role != 'admin':
#        return redirect('login_user')
#
#    stores = Store.objects.all()
#    print("Stores:", stores)
#
#    return render(request, 'posApp/admin_dashboard.html', {
#        'stores': stores,
#        'managers': CustomUser.objects.filter(role='manager'),
#        'test': stores
#    })
from django.conf import settings
def admin_dashboard(request):
    if request.user.role != 'admin':
        return redirect('login_user')

    stores = Store.objects.all()
   # print("Stores:", stores)
   # print("Database in use:", settings.DATABASES['default']['NAME'])
    managers = CustomUser.objects.filter(role='manager')

    return render(request, 'posApp/admin_dashboard.html', {
        'stores': stores,
        'managers': managers
    })




@login_required
def create_store(request):
    if request.user.role != 'admin':
        return redirect('login_user')

    if request.method == 'POST':
        name = request.POST['name']
        location = request.POST.get('location', '')
        Store.objects.create(name=name, location=location, owner=None)  # ← Explicitly set owner
        messages.success(request, f"Store '{name}' created successfully.")

    return redirect('admin_dashboard')


@login_required

def user_list(request):

    if request.user.role != 'admin':
        return redirect('login_user')

    users = CustomUser.objects.exclude(role='admin')
    stores = Store.objects.select_related('owner')

    context = {
        "users": users,
        "stores": stores
    }

    return render(request, 'posApp/user_list.html', context)


def renew_store_subscription(request):

    if request.method == "POST":

        store_id = request.POST.get("store_id")
        days = int(request.POST.get("days"))

        store = Store.objects.get(id=store_id)

        if store.activation_end and store.activation_end > timezone.now():

            store.activation_end += timedelta(days=days)

        else:
            store.activation_end = timezone.now() + timedelta(days=days)

        store.is_active = True
        store.save()

        messages.success(request, f"{store.name} subscription extended by {days} days.")

    return redirect("user_list")

from django.shortcuts import get_object_or_404


@login_required
def edit_user(request, user_id):
    if request.user.role != 'admin':
        return redirect('login_user')

    user = get_object_or_404(CustomUser, id=user_id)
    stores = Store.objects.all()

    if request.method == 'POST':
        user.username = request.POST['username']
        user.role = request.POST['role']

        # Optional password change
        new_password = request.POST.get('password')
        if new_password:
            user.set_password(new_password)

        user.save()

        # Update or create store assignment
        store_id = request.POST.get('store_id')
        if store_id:
            store = Store.objects.get(id=store_id)
            StoreUser.objects.update_or_create(user=user, defaults={'store': store})

        messages.success(request, f"User '{user.username}' updated successfully.")
        return redirect('user_list')

    # For GET requests
    try:
        assigned_store = StoreUser.objects.get(user=user).store
    except StoreUser.DoesNotExist:
        assigned_store = None

    return render(request, 'posApp/edit_user.html', {
        'user_obj': user,
        'stores': stores,
        'assigned_store': assigned_store,
    })



#@login_required
#def admin_dashboard(request):
#    return render(request, 'posApp/admin_dashboard.html', {'page_title': 'Admin Dashboard'})

@login_required
def manager_dashboard(request):
    return render(request, 'posApp/manager_dashboard.html', {'page_title': 'Manager Dashboard'})


from django.contrib import messages
from django.contrib.auth.hashers import make_password

from datetime import timedelta
from django.utils import timezone

def create_store_and_manager(request):

    if request.user.role != 'admin':
        return redirect('login_user')

    if request.method == 'POST':

        store_name = request.POST['store_name']
        store_location = request.POST.get('store_location', '')

        username = request.POST['username']
        password = request.POST['password']
        role = request.POST['role']

        activation_days = int(request.POST.get("activation_days", 30))

        start_date = timezone.now()
        end_date = start_date + timedelta(days=activation_days)

        store = Store.objects.create(
            name=store_name,
            location=store_location,
            activation_start=start_date,
            activation_end=end_date
        )

        manager = CustomUser.objects.create(
            username=username,
            password=make_password(password),
            role=role
        )

        store.owner = manager
        store.save()

        messages.success(
            request,
            f"Store '{store.name}' activated for {activation_days} days."
        )

        return redirect('admin_dashboard')

def check_store_subscription(request):

    if request.user.role == 'admin':
        return None

    store = request.user.stores.first() or request.user.owned_stores.first()

    if not store:
        return None

    if store.is_expired():
        return "Your store subscription has expired. Contact administrator."

    remaining_days = store.days_remaining()

    if remaining_days is not None and remaining_days <= 5:
        return f"Your store subscription expires in {remaining_days} days."

    return None



@login_required
@admin_manager_only
def export_sales_report(request):

    # =====================================================
    # STORE
    # =====================================================
    store = Store.objects.filter(
        owner=request.user
    ).first()

    if not store:
        return HttpResponse("No store assigned.")

    # =====================================================
    # FILTERS
    # =====================================================
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')

    if not start_date or not end_date:
        today = timezone.now().date()
        start_date = today
        end_date = today

    # =====================================================
    # SALES
    # =====================================================
    sales_queryset = Sales.objects.filter(
        store=store,
        date_added__date__range=[start_date, end_date]
    )

    # =====================================================
    # CREATE WORKBOOK
    # =====================================================
    wb = openpyxl.Workbook()

    ws = wb.active

    ws.title = "Sales Report"

    # =====================================================
    # HEADERS
    # =====================================================
    headers = [

        "Date",
        "Product",
        "Stock Available",
        "Qty Sold",
        "Cost Price",
        "Selling Price",
        "Revenue",
        "Profit",
        "Margin %",

    ]

    ws.append(headers)

    # bold header
    for cell in ws[1]:
        cell.font = Font(bold=True)

    # =====================================================
    # PRODUCTS
    # =====================================================
    products = Product.objects.filter(
    store=store,
    salesitem__sale__in=sales_queryset
    ).distinct().order_by('name')

    for product in products:

        # ---------------------------------------------
        # ITEMS
        # ---------------------------------------------
        items = SalesItem.objects.filter(
            sale__in=sales_queryset,
            product=product
        )

        # ---------------------------------------------
        # QTY SOLD
        # ---------------------------------------------
        qty_sold = items.aggregate(
            total=Sum('qty')
        )['total'] or Decimal("0.000")

        # ---------------------------------------------
        # REVENUE
        # ---------------------------------------------
        revenue = items.aggregate(
            total=Sum('total')
        )['total'] or Decimal("0.00")

        # ---------------------------------------------
        # COST
        # ---------------------------------------------
        total_cost = (
            Decimal(str(qty_sold)) *
            Decimal(str(product.cost_price or 0))
        )

        # ---------------------------------------------
        # PROFIT
        # ---------------------------------------------
        profit = Decimal(str(revenue)) - total_cost

        # ---------------------------------------------
        # MARGIN
        # ---------------------------------------------
        margin = Decimal("0.00")

        if revenue and Decimal(str(revenue)) > 0:

            margin = (
                profit / Decimal(str(revenue))
            ) * 100

        # ---------------------------------------------
        # STOCK
        # ---------------------------------------------
        stock_available = product.get_remaining_quantity(store)

        # ---------------------------------------------
        # ROW
        # ---------------------------------------------
        ws.append([

            str(start_date) + " to " + str(end_date),

            product.name,

            float(stock_available),

            float(qty_sold),

            float(product.cost_price or 0),

            float(product.price or 0),

            float(revenue),

            float(profit),

            round(float(margin), 2),

        ])

    # =====================================================
    # AUTO WIDTH
    # =====================================================
    for column_cells in ws.columns:

        length = max(
            len(str(cell.value or ""))
            for cell in column_cells
        )

        col_letter = get_column_letter(
            column_cells[0].column
        )

        ws.column_dimensions[col_letter].width = length + 5

    # =====================================================
    # RESPONSE
    # =====================================================
    response = HttpResponse(
        content_type=
        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

    response[
        'Content-Disposition'
    ] = f'attachment; filename=Sales_Report_{start_date}_{end_date}.xlsx'

    wb.save(response)

    return response



from django.utils import timezone
from datetime import datetime
from .models import Sales, SalesItem, Expenditure, Product
from django.core.paginator import Paginator


from decimal import Decimal
import calendar
from decimal import Decimal
from django.core.paginator import Paginator
from django.db.models import Sum
from django.utils import timezone
import calendar


# views.py

from decimal import Decimal
import calendar

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from .models import (
    Store,
    Sales,
    SalesItem,
    Product,
    Expenditure,
)




@login_required
@admin_manager_only
def report_view(request):

    # =========================================================
    # STORE
    # =========================================================
    store = Store.objects.filter(
        owner=request.user
    ).first()

    if not store:
        return render(
            request,
            'posApp/report.html',
            {
                'error': 'No store assigned.'
            }
        )

    # =========================================================
    # FILTERS
    # =========================================================
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')

    include_tax = request.GET.get('include_tax') == 'on'
    include_expense = request.GET.get('include_expense') == 'on'

    # default today
    if not start_date or not end_date:
        today = timezone.now().date()
        start_date = today
        end_date = today

    # =========================================================
    # SALES QUERYSET
    # =========================================================
    sales_queryset = Sales.objects.filter(
        store=store,
        date_added__date__range=[start_date, end_date]
    ).order_by('-date_added')

    # =========================================================
    # TOTAL SALES
    # =========================================================
    if include_tax:

        total_sales = sum(
            Decimal(str(s.grand_total or 0))
            for s in sales_queryset
        )

        tax_amount = sum(
            Decimal(str(s.tax_amount or 0))
            for s in sales_queryset
        )

    else:

        total_sales = sum(
            Decimal(str(s.sub_total or 0))
            for s in sales_queryset
        )

        tax_amount = Decimal("0.00")

    # =========================================================
    # SALES ITEMS
    # =========================================================
    sale_items_queryset = SalesItem.objects.filter(
        sale__in=sales_queryset
    )

    # =========================================================
    # TOTAL COST
    # =========================================================
    total_cost = Decimal("0.00")

    for item in sale_items_queryset:

        if item.product:

            total_cost += (
                Decimal(str(item.qty or 0)) *
                Decimal(str(item.product.cost_price or 0))
            )

    # =========================================================
    # EXPENSES
    # =========================================================
    total_expense = Decimal("0.00")

    if include_expense:

        expenses = Expenditure.objects.filter(
            store=store,
            date_spent__range=[start_date, end_date]
        )

        total_expense = sum(
            Decimal(str(exp.amount or 0))
            for exp in expenses
        )

    # =========================================================
    # PROFIT
    # =========================================================
    profit = total_sales - total_cost - total_expense

    # =========================================================
    # PRODUCT ANALYTICS
    # =========================================================
    products = Product.objects.filter(
    store=store,
    salesitem__sale__in=sales_queryset
    ).distinct().order_by('name')
    product_analytics = []

    for product in products:

        # -----------------------------------------
        # ITEMS SOLD FOR THIS PRODUCT
        # -----------------------------------------
        product_sale_items = sale_items_queryset.filter(
            product=product
        )

        # -----------------------------------------
        # QUANTITY SOLD
        # -----------------------------------------
        qty_sold = product_sale_items.aggregate(
            total=Sum('qty')
        )['total'] or Decimal("0.000")

        # -----------------------------------------
        # REVENUE
        # -----------------------------------------
        revenue = product_sale_items.aggregate(
            total=Sum('total')
        )['total'] or Decimal("0.00")

        # -----------------------------------------
        # COST
        # -----------------------------------------
        cost_price = Decimal(str(product.cost_price or 0))

        total_product_cost = (
            Decimal(str(qty_sold)) * cost_price
        )

        # -----------------------------------------
        # PROFIT
        # -----------------------------------------
        product_profit = (
            Decimal(str(revenue)) - total_product_cost
        )

        # -----------------------------------------
        # PROFIT MARGIN
        # -----------------------------------------
        margin = Decimal("0.00")

        if revenue and Decimal(str(revenue)) > 0:

            margin = (
                (product_profit / Decimal(str(revenue))) * 100
            )

        # -----------------------------------------
        # REAL FIFO STOCK AVAILABLE
        # -----------------------------------------
        stock_available = product.get_remaining_quantity(store)

        # -----------------------------------------
        # APPEND
        # -----------------------------------------
        product_analytics.append({

            'product': product,

            'stock_available': Decimal(
                str(stock_available or 0)
            ),

            'qty_sold': Decimal(
                str(qty_sold or 0)
            ),

            'cost_price': cost_price,

            'selling_price': Decimal(
                str(product.price or 0)
            ),

            'revenue': Decimal(
                str(revenue or 0)
            ),

            'profit': Decimal(
                str(product_profit or 0)
            ),

            'margin': Decimal(
                str(margin or 0)
            ),

        })

    # =========================================================
    # MONTHLY EXPENSE CHART
    # =========================================================
    year = timezone.now().year

    months = [
        calendar.month_name[m]
        for m in range(1, 13)
    ]

    monthly_expenses = []

    for month in range(1, 13):

        total = Expenditure.objects.filter(
            store=store,
            date_spent__year=year,
            date_spent__month=month
        ).aggregate(
            total=Sum('amount')
        )['total'] or Decimal("0.00")

        monthly_expenses.append(float(total))

    # =========================================================
    # PAGINATION
    # =========================================================
    paginator = Paginator(sales_queryset, 10)

    page_number = request.GET.get('page')

    sales = paginator.get_page(page_number)

    # =========================================================
    # CONTEXT
    # =========================================================
    context = {

        # -----------------------------------------
        # SALES
        # -----------------------------------------
        'sales': sales,

        # -----------------------------------------
        # FILTERS
        # -----------------------------------------
        'start_date': start_date,
        'end_date': end_date,

        'include_tax': include_tax,
        'include_expense': include_expense,

        # -----------------------------------------
        # KPI
        # -----------------------------------------
        'total_sales': total_sales,
        'total_cost': total_cost,
        'tax_amount': tax_amount,
        'total_expense': total_expense,
        'profit': profit,

        # -----------------------------------------
        # ANALYTICS
        # -----------------------------------------
        'product_analytics': product_analytics,

        # -----------------------------------------
        # CHARTS
        # -----------------------------------------
        'months': months,
        'monthly_expenses': monthly_expenses,
    }

    return render(
        request,
        'posApp/report.html',
        context
    )

import calendar

from .models import Expenditure
from .forms import ExpenditureForm,  CreateCashierForm, ChangeUserPasswordForm


def expenditure_list(request):

    store = Store.objects.filter(owner=request.user).first()
    expenditures = Expenditure.objects.filter(store=store).order_by('-date_spent')
    total_expense = expenditures.aggregate(models.Sum('amount'))['amount__sum'] or 0
    return render(request, 'expenditures/list.html', {
        'expenditures': expenditures,
        'total_expense': total_expense,
    })

def add_expenditure(request):
    store = Store.objects.filter(owner=request.user).first()
    if request.method == 'POST':
        form = ExpenditureForm(request.POST)
        if form.is_valid():
            expenditure = form.save(commit=False)
            expenditure.store = store
            expenditure.added_by = request.user
            expenditure.save()
            return redirect('expenditure_list')
    else:
        form = ExpenditureForm()

    return render(request, 'expenditures/add.html', {
        'form': form,
        'today_date': date.today().isoformat()
    })


@admin_manager_only
def delete_expenditure(request, pk):
    expenditure = get_object_or_404(Expenditure, pk=pk, store__owner=request.user)
    expenditure.delete()
    messages.success(request, "Expenditure deleted successfully.")
    return redirect('expenditure_list')



def stock_view(request):
    store = Store.objects.filter(owner=request.user).first()

    current_stock = Product.objects.filter(quantity__gt=0, store=store)
    sold_out = Product.objects.filter(quantity=0, store=store)
    new_stock = Product.objects.filter(
        date_added__gte=timezone.now() - timedelta(days=7),
        store=store
    )

    context = {
        'current_stock': current_stock,
        'sold_out': sold_out,
        'new_stock': new_stock,
    }
    return render(request, 'stock_list.html', context)


def stock_overview(request):
    recent_threshold = now() - timedelta(days=7)  # Define 'new' stock as last 7 days

    current_stock = Product.objects.filter(quantity__gt=0)
    sold_out = Product.objects.filter(quantity=0)
    new_stock = Product.objects.filter(date_added__gte=recent_threshold)

    context = {
        'current_stock': current_stock,
        'sold_out': sold_out,
        'new_stock': new_stock,
    }
    return render(request, 'stock/overview.html', context)


def expenditure_report(request):
    expenditures = Expenditure.objects.all()
    type_filter = request.GET.get('type')
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')

    if type_filter:
        expenditures = expenditures.filter(type=type_filter)

    if start_date:
        expenditures = expenditures.filter(date__gte=parse_date(start_date))

    if end_date:
        expenditures = expenditures.filter(date__lte=parse_date(end_date))

    total_spent = expenditures.aggregate(Sum('amount'))['amount__sum'] or 0

    # Data for chart
    chart_data = expenditures.values('date').annotate(total=Sum('amount')).order_by('date')

    context = {
        'expenditures': expenditures,
        'total_spent': total_spent,
        'chart_data': list(chart_data),
    }
    return render(request, 'expenditures/report.html', context)

from .forms import CustomerForm, SupplierForm
def get_user_store(user):
    if hasattr(user, 'store'):
        return user.store
    return Store.objects.filter(owner=user).first()

@login_required
def add_customer(request):
    #store = get_user_store(request.user)
    store= Store.objects.filter(owner=request.user).first()
    # Ensure user has an assigned store
    if not store:
        messages.error(request, "You must be assigned to a store to add customers.")
        return redirect('customer-list')

    if request.method == 'POST':
        form = CustomerForm(request.POST)
        if form.is_valid():
            customer = form.save(commit=False)
            customer.store = store  # Use the retrieved store
            customer.save()
            return redirect('customer-list')
    else:
        form = CustomerForm()

    return render(request, 'posApp/add_customer.html', {'form': form})

@login_required
def add_supplier(request):
    store= Store.objects.filter(owner=request.user).first()
    # Ensure user has an assigned store
    if not store:
        messages.error(request, "You must be assigned to a store to add customers.")
        return redirect('supplier-list')

    if request.method == 'POST':
        form = SupplierForm(request.POST)
        if form.is_valid():
            supplier = form.save(commit=False)
            supplier.store = store
            supplier.save()
            return redirect('supplier-list')
    else:
        form = SupplierForm()
    return render(request, 'posApp/add_supplier.html', {'form': form})

from django.db.models import Q

def customer_list(request):
    stores = Store.objects.filter(owner=request.user)
    customers = Customer.objects.filter(store__in=stores).all()
    return render(request, 'posApp/customer_list.html', {'customers': customers})


def supplier_list(request):
    stores = Store.objects.filter(owner=request.user)
    suppliers = Supplier.objects.filter(store__in=stores).all()
    return render(request, 'posApp/supplier_list.html', {'suppliers': suppliers})





from .models import StockEntry
from .forms import StockEntryForm

@admin_manager_only
def add_stock_entry(request):
    if request.method == 'POST':
        form = StockEntryForm(request.POST, user=request.user)
        if form.is_valid():
            stock_entry = form.save(commit=False)
            stock_entry.remaining_quantity = stock_entry.quantity
            stock_entry.save()
            return redirect('stock_entry_list')
    else:
        form = StockEntryForm(user=request.user)

    return render(request, 'stock/add_stock_entry.html', {'form': form})


def stock_entry_list(request):
    stores = Store.objects.filter(owner=request.user)
    entries = StockEntry.objects.filter(product__store__in=stores).order_by('-date_received')

   # entries = StockEntry.objects.select_related('product').order_by('-date_received')
    return render(request, 'posApp/stock_entry_list.html', {'entries': entries})



from django.db import transaction
from django.shortcuts import get_object_or_404
from .models import Product, StockEntry, SalesItem, Sales, Unit

from django.db import transaction
from django.shortcuts import get_object_or_404
#from .models import Sales, SalesItem, Product, StockEntry
#
#
#
#@transaction.atomic
#def process_checkout(cart_items, store, user, sub_total, tax, tax_amount, grand_total, tendered_amount, amount_change):
#    # Create the main Sales record
#    sale = Sales.objects.create(
#        store=store,
#        cashier=user,
#        sub_total=sub_total,
#        tax=tax,
#        tax_amount=tax_amount,
#        grand_total=grand_total,
#        tendered_amount=tendered_amount,
#        amount_change=amount_change
#    )
#
#    for item in cart_items:
#        product_id = item['product_id']
#        qty_to_deduct = Decimal(str(item['qty']))
#
#        try:
#            product = Product.objects.get(id=product_id, store=store)
#        except Product.MultipleObjectsReturned:
#            raise ValueError(f"Multiple products found for ID {product_id} in store '{store.name}'")
#        except Product.DoesNotExist:
#            raise ValueError(f"Product ID {product_id} does not exist in store '{store.name}'")
#
#        price = Decimal(str(product.price))
#
#        # Get FIFO stock entries
#        stock_entries = StockEntry.objects.select_for_update().filter(
#            product=product,
#            store=store,
#            remaining_quantity__gt=0
#        ).order_by('date_received')
#
#        total_available = sum(entry.remaining_quantity for entry in stock_entries)
#        if total_available < qty_to_deduct:
#            raise ValueError(f"Not enough stock for '{product.name}' in store '{store.name}'")
#
#        # Deduct stock using FIFO
#        remaining_qty = qty_to_deduct
#        for entry in stock_entries:
#            if remaining_qty <= 0:
#                break
#            used_qty = min(entry.remaining_quantity, remaining_qty)
#            entry.remaining_quantity -= used_qty
#            entry.save()
#            remaining_qty -= used_qty
#
#        # Record the sale item
#        SalesItem.objects.create(
#            product=product,
#            qty=qty_to_deduct,
#            price=price,
#            total=qty_to_deduct * price,
#            sale=sale
#        )
#
#        # Recalculate product stock from StockEntry
#        new_total_stock = StockEntry.objects.filter(
#            product=product,
#            store=store
#        ).aggregate(total_remaining=Sum('remaining_quantity'))['total_remaining'] or 0
#
#        product.stock = new_total_stock
#        product.save()
#
#return sale


from .models import Product, StockEntry, Sales, SalesItem, StockMovement


@transaction.atomic
def process_checkout(cart_items, store, user, sub_total, tax, tax_amount, grand_total, tendered_amount, amount_change):

    sale = Sales.objects.create(
        store=store,
        cashier=user,
        sub_total=sub_total,
        tax=tax,
        tax_amount=tax_amount,
        grand_total=grand_total,
        tendered_amount=tendered_amount,
        amount_change=amount_change
    )

    for item in cart_items:
        product_id = item['product_id']
        qty_to_deduct = Decimal(str(item['qty']))

        product = Product.objects.get(id=product_id, store=store)
        price = Decimal(str(product.price))

        stock_entries = StockEntry.objects.select_for_update().filter(
            product=product,
            store=store,
            remaining_quantity__gt=0
        ).order_by('date_received')

        total_available = sum(e.remaining_quantity for e in stock_entries)
        if total_available < qty_to_deduct:
            raise ValueError(f"Not enough stock for '{product.name}'")

        # FIFO deduction
        remaining_qty = qty_to_deduct
        for entry in stock_entries:
            if remaining_qty <= 0:
                break

            used_qty = min(entry.remaining_quantity, remaining_qty)
            entry.remaining_quantity -= used_qty
            entry.save()
            remaining_qty -= used_qty

        # create sale item
        SalesItem.objects.create(
            product=product,
            qty=qty_to_deduct,
            price=price,
            total=qty_to_deduct * price,
            sale=sale
        )

        # 🔥 create ledger movement (VERY IMPORTANT)
        StockMovement.objects.create(
            product=product,
            store=store,
            movement_type="SALE",
            quantity=-qty_to_deduct,
            reference=f"SALE-{sale.id}",
            created_by=user
        )

        # update product stock
        new_total_stock = StockEntry.objects.filter(
            product=product,
            store=store
        ).aggregate(total_remaining=Sum('remaining_quantity'))['total_remaining'] or 0

        product.stock = new_total_stock
        product.save()

    return sale




def get_current_stock(product):
    return sum(entry.remaining_quantity for entry in StockEntry.objects.filter(product=product))


@login_required
def credit_sales(request):
    store = Store.objects.filter(owner=request.user).first()
    products = Product.objects.filter(store=store)
    customers = Customer.objects.filter(store=store)

    if request.method == 'POST':
        customer_id = request.POST.get('customer_id')
        due_date = request.POST.get('due_date')
        amount_paid = Decimal(request.POST.get('amount_paid') or 0)
        product_ids = request.POST.getlist('product_id[]')
        qtys = request.POST.getlist('qty[]')

        if not customer_id or not due_date or not product_ids:
            messages.error(request, "Missing fields.")
            return redirect('credit-sale')

        sub_total = Decimal('0.00')
        cart_items = []

        for i, pid in enumerate(product_ids):
            product = Product.objects.get(id=pid)
            qty = Decimal(qtys[i])
            cart_items.append({'product': product, 'qty': qty})
            sub_total += product.price * qty

        tax = Decimal('0.18')
        tax_amount = sub_total * tax
        grand_total = sub_total + tax_amount
        amount_change = amount_paid - grand_total

        # Save the sale
        sale = Sales.objects.create(
            store=store,
            user=request.user,
            cashier=request.user,
            sub_total=sub_total,
            tax=tax,
            tax_amount=tax_amount,
            grand_total=grand_total,
            tendered_amount=amount_paid,
            amount_change=amount_change,
            date_added=timezone.now()
        )

        # Save each product in SalesItem
        for item in cart_items:
            SalesItem.objects.create(
                sale=sale,
                product=item['product'],
                qty=item['qty'],
                price=item['product'].price
            )

        # Optional: Record credit metadata if needed (e.g., due_date, customer)
        sale.customer = Customer.objects.get(id=customer_id)
        sale.due_date = due_date  # Add `due_date` to your Sales model if needed
        sale.save()

        messages.success(request, "Credit sale recorded.")
        return redirect('sales-page')

    return render(request, 'posApp/credit_sales.html', {
        'products': products,
        'customers': customers,
    })


@login_required
def credit_sale_view(request):
    store = Store.objects.filter(owner=request.user).first()
    customers = Customer.objects.filter(store=store)
    return render(request, 'posApp/credit_sale.html', {'customers': customers})

@login_required
def credit_sales_report(request):
    store = Store.objects.filter(owner=request.user).first()
    credit_sales = Sales.objects.filter(
        store=store,
        tendered_amount__lt=F('grand_total')
    ).select_related('user', 'cashier').order_by('-date_added')

    return render(request, 'posApp/credit_sales_report.html', {
        'credit_sales': credit_sales
    })



from decimal import Decimal

@login_required
@require_POST
def save_credit_sale(request):
    store = Store.objects.filter(owner=request.user).first()
    customer_id = request.POST.get('customer')
    customer = Customer.objects.filter(id=customer_id, store=store).first()
    amount_paid = Decimal(request.POST.get('amount_paid', 0))

    # Simulated for now: You'd typically receive products via JS/AJAX
    # For now assume it's predefined or hardcoded for example purposes
    cart_items = [
        {'product_id': 1, 'qty': 2},
        {'product_id': 2, 'qty': 1}
    ]

    sub_total = Decimal(0)
    for item in cart_items:
        product = Product.objects.get(id=item['product_id'], store=store)
        sub_total += Decimal(product.price) * Decimal(item['qty'])

    tax = Decimal('0.18')
    tax_amount = sub_total * tax
    grand_total = sub_total + tax_amount
    balance = grand_total - amount_paid

    if amount_paid >= grand_total:
        status = 'paid'
    elif amount_paid > 0:
        status = 'partial'
    else:
        status = 'unpaid'

    sale = Sales.objects.create(
        store=store,
        user=request.user,
        cashier=request.user,
        sub_total=sub_total,
        tax=tax,
        tax_amount=tax_amount,
        grand_total=grand_total,
        tendered_amount=amount_paid,
        amount_change=Decimal('0.00'),
        customer=customer,
        payment_status=status
    )

    # Add SalesItems and deduct from FIFO stock here

    return redirect('credit-sales')




User = get_user_model()

# ----------------- CREATE CASHIER -----------------
@admin_manager_only
def create_cashier(request):
    if request.method == "POST":
        form = CreateCashierForm(request.POST, user=request.user)

        if form.is_valid():
            username = form.cleaned_data["username"]
            password = form.cleaned_data["password"]
            store = form.cleaned_data["store"]  # Already validated store

            # Create cashier
            cashier = CustomUser.objects.create_user(
                username=username,
                password=password,
                role="cashier"
            )

            # Assign cashier to store
            store.cashiers.add(cashier)

            messages.success(request, "Cashier created successfully.")
            return redirect("create-cashier")
        else:
            return render(request, "posApp/create_cashier.html", {"form": form})

    form = CreateCashierForm(user=request.user)
    return render(request, "posApp/create_cashier.html", {"form": form})



# ----------------- CHANGE USER PASSWORD -----------------
@admin_manager_only
@login_required
def change_user_password(request):
    manager = request.user  # logged-in manager

    if request.method == "POST":
        form = ChangeUserPasswordForm(request.POST, manager=manager)
        if form.is_valid():
            user = form.cleaned_data['user']
            user.set_password(form.cleaned_data['new_password'])
            user.save()
            messages.success(request, "Password changed successfully!")
            return redirect("change_user_password")
    else:
        form = ChangeUserPasswordForm(manager=manager)

    return render(request, "posApp/change_user_password.html", {"form": form})






from .forms import StoreSettingsForm, StoreForm
from .models import StoreUser, StoreSettings

@login_required
def store_settings(request):

    store = Store.objects.filter(owner=request.user).first()

    if not store:
        messages.error(request, "No store assigned to your account.")
        return redirect("pos-page")

    settings, _ = StoreSettings.objects.get_or_create(store=store)

    if request.method == "POST":
        store_form = StoreForm(request.POST, instance=store)
        settings_form = StoreSettingsForm(request.POST, instance=settings)

        if store_form.is_valid() and settings_form.is_valid():
            store_form.save()
            settings_form.save()
            messages.success(request, "Settings updated successfully")
            return redirect("store-settings")
    else:
        store_form = StoreForm(instance=store)
        settings_form = StoreSettingsForm(instance=settings)

    return render(request, "posApp/settings.html", {
        "form": settings_form,
        "store_form": store_form,
    })



def stock_ledger(request, product_id, store_id):
    product = get_object_or_404(Product, id=product_id)
    store = get_object_or_404(Store, id=store_id)

    movements = product.movements.filter(store=store)

    balance = 0
    rows = []

    for m in movements:
        balance += m.quantity
        rows.append((m, balance))

    return render(request, "posApp/stock_ledger.html", {
        "product": product,
        "rows": rows,
        "store": store
    })




import pandas as pd
from django.http import HttpResponse

def export_products_excel(request):
    store = Store.objects.filter(owner=request.user).first()

    qs = Product.objects.filter(store=store).select_related('category', 'unit')

    data = []
    for p in qs:
        data.append({
            "code": p.code,
            "name": p.name,
            "category": p.category.name if p.category else "",
            "price": p.price,
            "cost_price": p.cost_price,
            "unit": p.unit.short_name if p.unit else "",
            "low_stock_threshold": p.low_stock_threshold,
        })

    df = pd.DataFrame(data)

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = "attachment; filename=products.xlsx"

    df.to_excel(response, index=False)
    return response


def download_product_template(request):
    df = pd.DataFrame(columns=[
        "code",
        "name",
        "category",
        "price",
        "cost_price",
        "unit",
        "low_stock_threshold",
        "opening_stock"   # ✅ NEW
    ])

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = "attachment; filename=product_template.xlsx"

    df.to_excel(response, index=False)
    return response



from decimal import Decimal, InvalidOperation
import pandas as pd
from django.contrib import messages
from django.shortcuts import redirect
from .models import Product, Category, Unit, Store
from decimal import Decimal, InvalidOperation
import pandas as pd
from django.contrib import messages
from django.shortcuts import redirect
from django.db import transaction

@transaction.atomic
def import_products_excel(request):
    if request.method != "POST":
        return redirect("product-page")

    file = request.FILES.get("file")
    store = Store.objects.filter(owner=request.user).first()

    if not file or not store:
        messages.error(request, "Invalid import request")
        return redirect("product-page")

    df = pd.read_excel(file)
    df.columns = df.columns.str.lower()  # ✅ normalize headers

    REQUIRED_COLUMNS = {"name", "price", "cost_price"}
    missing = REQUIRED_COLUMNS - set(df.columns)

    if missing:
        messages.error(
            request,
            f"Missing required columns: {', '.join(missing)}"
        )
        return redirect("product-page")

    for _, row in df.iterrows():

        # ---------- REQUIRED ----------
        name = str(row.get("name", "")).strip()
        if not name:
            continue

        try:
            price = Decimal(row.get("price"))
            cost_price = Decimal(row.get("cost_price"))
        except (InvalidOperation, TypeError):
            continue

        # ---------- OPTIONAL ----------
        code = str(row.get("code")).strip() if not pd.isna(row.get("code")) else None

        category = None
        if "category" in df.columns and not pd.isna(row.get("category")):
            category, _ = Category.objects.get_or_create(
                name=str(row["category"]).strip(),
                store=store
            )

        unit = None
        if "unit" in df.columns and not pd.isna(row.get("unit")):
            unit, _ = Unit.objects.get_or_create(
                short_name=str(row["unit"]).strip(),
                store=store
            )

        low_stock = Decimal("10")
        if "low_stock_threshold" in df.columns and not pd.isna(row.get("low_stock_threshold")):
            try:
                low_stock = Decimal(row["low_stock_threshold"])
            except InvalidOperation:
                pass

        # ---------- OPENING STOCK ----------
        opening_stock = Decimal("0")
        if "opening_stock" in df.columns and not pd.isna(row.get("opening_stock")):
            try:
                opening_stock = Decimal(row["opening_stock"])
            except InvalidOperation:
                opening_stock = Decimal("0")

        # ---------- AUTO CODE ----------
        if not code:
            code = f"PRD-{store.id}-{Product.objects.count() + 1}"

        product, created = Product.objects.update_or_create(
            code=code,
            store=store,
            defaults={
                "name": name,
                "category": category,
                "price": price,
                "cost_price": cost_price,
                "unit": unit,
                "low_stock_threshold": low_stock,
            }
        )

        # ---------- CREATE STOCK ENTRY ----------
        if opening_stock > 0:
            StockEntry.objects.create(
                product=product,
                store=store,
                quantity=opening_stock,
                remaining_quantity=opening_stock,
                cost_price=cost_price
            )
            # 🔥 StockMovement(IN) auto-created in StockEntry.save()

    messages.success(request, "Products and opening stock imported successfully")
    return redirect("product-page")


def download_stock_template(request):
    df = pd.DataFrame(columns=[
        "product_code","product_name", "quantity", "cost_price", "date_received"
    ])

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = "attachment; filename=stock_template.xlsx"

    df.to_excel(response, index=False)
    return response



import pandas as pd
from django.db import transaction
from django.shortcuts import redirect
from django.contrib import messages
from datetime import date

@transaction.atomic
def import_stock_excel(request):
    if request.method == "POST":
        file = request.FILES.get('file')
        if not file:
            messages.error(request, "No file uploaded.")
            return redirect(request.META.get('HTTP_REFERER'))

        df = pd.read_excel(file)

        user = request.user
        store = user.assigned_stores.first() if user.role == "cashier" else Store.objects.filter(owner=user).first()

        for _, row in df.iterrows():
            product = Product.objects.filter(
                code=row['product_code'],
                store=store
            ).first()

            if not product:
                continue  # skip invalid products

            qty = int(row['quantity'])
            cost = float(row['cost_price'])
            received = row.get('date_received', date.today())

            StockEntry.objects.create(
                product=product,
                store=store,
                quantity=qty,
                remaining_quantity=qty,
                cost_price=cost,
                date_received=received
            )

        messages.success(request, "Stock imported successfully.")
        return redirect(request.META.get('HTTP_REFERER'))



import pandas as pd
from django.http import HttpResponse

def export_stock_excel(request):
    user = request.user
    store = user.assigned_stores.first() if user.role == "cashier" else Store.objects.filter(owner=user).first()

    data = []
    products = Product.objects.filter(store=store)

    for p in products:
        data.append({
            "product_code": p.code,
            "product_name": p.name,
            "current_stock": p.get_remaining_quantity(store),
            "selling_price": p.price,
            "unit": p.unit.short_name if p.unit else ""
        })

    df = pd.DataFrame(data)

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = 'attachment; filename=current_stock.xlsx'

    df.to_excel(response, index=False)
    return response



#def edit_stock_entry(request, pk):
#    store = Store.objects.filter(owner=request.user).first()
#    entry = get_object_or_404(StockEntry, pk=pk, store=store)
#
#    if request.method == "POST":
#        form = StockEntryForm(request.POST, instance=entry)
#        if form.is_valid():
#            form.save()
#            messages.success(request, "Stock entry updated successfully.")
#            return redirect("stock_entry_list")
#    else:
#        form = StockEntryForm(instance=entry)
#
#    # Pass to stock_entry_list template for modal
#    entries = StockEntry.objects.all().order_by('-date_received')  # existing list
#    return render(request, "posApp/stock_entry_list.html", {
#        "entries": entries,
#        "form": form,
#        "edit_entry": entry,
#        "title": "Edit Stock Entry"
#    })

from django.shortcuts import get_object_or_404, redirect
from django.contrib import messages
from .models import StockEntry

def edit_stock_entry(request, entry_id):
    entry = get_object_or_404(StockEntry, id=entry_id)

    old_quantity = entry.quantity
    old_remaining = entry.remaining_quantity

    sold_quantity = old_quantity - old_remaining  # 🔑 critical

    if request.method == "POST":
        try:
            new_quantity = float(request.POST.get("quantity"))
            new_price = float(request.POST.get("price"))

            # ❌ prevent invalid edits
            if new_quantity < sold_quantity:
                messages.error(
                    request,
                    f"Cannot set quantity below already sold amount ({sold_quantity})."
                )
                return redirect(request.META.get("HTTP_REFERER", "stock_entry_list"))

            # ✅ correct replacement logic
            entry.quantity = new_quantity
            entry.cost_price = new_price
            entry.remaining_quantity = new_quantity - sold_quantity

            entry.save()

            messages.success(
                request,
                f"Stock updated correctly. Remaining stock is now {entry.remaining_quantity}."
            )

        except (ValueError, TypeError):
            messages.error(request, "Invalid values provided.")

        return redirect(request.META.get("HTTP_REFERER", "stock_entry_list"))

@require_POST
def delete_stock_entry(request, pk):
    entry = get_object_or_404(StockEntry, pk=pk)
    entry.delete()
    messages.success(request, "Stock entry deleted successfully.")
    return redirect("stock_entry_list")





from datetime import datetime

from django.shortcuts import render
from django.db.models import Sum, Count
from django.db.models.functions import (
    TruncDate,
    TruncWeek,
    TruncMonth
)

from .models import Sales


def sales_statement(request):

    current_stores = Store.objects.filter(
    owner=request.user
    )
    
    sales = Sales.objects.none()
    
    if current_stores.exists():
        sales = Sales.objects.filter(
            store__in=current_stores
        ).order_by('-date_added')

    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')
    sale_type = request.GET.get('sale_type', 'all')
    view_type = request.GET.get('view_type', 'both')

    report_rows = []
    summary = {}

    if start_date and end_date:

        sales = sales.filter(
            date_added__date__range=[
                start_date,
                end_date
            ]
        )

        if sale_type == 'paid':
            sales = sales.filter(payment_status='paid')

        elif sale_type == 'partial':
            sales = sales.filter(payment_status='partial')

        elif sale_type == 'credit':
            sales = sales.filter(is_credit=True)

        start = datetime.strptime(
            start_date,
            "%Y-%m-%d"
        ).date()

        end = datetime.strptime(
            end_date,
            "%Y-%m-%d"
        ).date()

        days = (end - start).days

        if days <= 14:

            grouped = (
                sales
                .annotate(period=TruncDate('date_added'))
                .values('period')
                .annotate(
                    receipts=Count('id'),
                    net_sales=Sum('sub_total'),
                    tax_sales=Sum('tax_amount'),
                    gross_sales=Sum('grand_total')
                )
                .order_by('period')
            )

        elif days <= 90:

            grouped = (
                sales
                .annotate(period=TruncWeek('date_added'))
                .values('period')
                .annotate(
                    receipts=Count('id'),
                    net_sales=Sum('sub_total'),
                    tax_sales=Sum('tax_amount'),
                    gross_sales=Sum('grand_total')
                )
                .order_by('period')
            )

        else:

            grouped = (
                sales
                .annotate(period=TruncMonth('date_added'))
                .values('period')
                .annotate(
                    receipts=Count('id'),
                    net_sales=Sum('sub_total'),
                    tax_sales=Sum('tax_amount'),
                    gross_sales=Sum('grand_total')
                )
                .order_by('period')
            )

        report_rows = grouped

        summary = sales.aggregate(
            total_receipts=Count('id'),
            net_total=Sum('sub_total'),
            tax_total=Sum('tax_amount'),
            gross_total=Sum('grand_total'),
            paid_total=Sum('amount_paid')
        )

    context = {
        'report_rows': report_rows,
        'summary': summary,
        'start_date': start_date,
        'end_date': end_date,
        'sale_type': sale_type,
        'view_type': view_type,
    }

    return render(
        request,
        'posApp/sales_statement.html',
        context
    )

from django.db.models import Sum, Count
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from openpyxl import Workbook
from django.http import HttpResponse
from django.db.models import Sum, Count
from django.db.models.functions import TruncDate


def export_sales_statement_excel(request):

    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')
    sale_type = request.GET.get('sale_type', 'all')
    
    current_stores = Store.objects.filter(
    owner=request.user
    )
    
    
    sales = Sales.objects.filter(
        store__in=current_stores,
        date_added__date__range=[start_date, end_date]
    ).select_related(
        'customer',
        'cashier',
        'store'
    )

    
    
    if sale_type == 'paid':
        sales = sales.filter(payment_status='paid')

    elif sale_type == 'partial':
        sales = sales.filter(payment_status='partial')

    elif sale_type == 'credit':
        sales = sales.filter(is_credit=True)

    summary = sales.aggregate(
        total_receipts=Count('id'),
        net_total=Sum('sub_total'),
        tax_total=Sum('tax_amount'),
        gross_total=Sum('grand_total'),
        paid_total=Sum('amount_paid')
    )

    gross_total = summary['gross_total'] or 0
    paid_total = summary['paid_total'] or 0

    outstanding = gross_total - paid_total

    start = datetime.strptime(
    start_date,
    "%Y-%m-%d"
    ).date()
    
    end = datetime.strptime(
        end_date,
        "%Y-%m-%d"
    ).date()
    
    days = (end - start).days

    wb = Workbook()

    # ==================================================
    # SHEET 1 : EXECUTIVE SUMMARY
    # ==================================================

    ws = wb.active
    ws.title = "Executive Summary"

    title_font = Font(size=16, bold=True)
    header_font = Font(bold=True)

    header_fill = PatternFill(
        "solid",
        fgColor="D9EAD3"
    )

    ws.merge_cells('A1:B1')
    ws['A1'] = "SALES STATEMENT REPORT"
    ws['A1'].font = title_font

    row = 3

    ws[f'A{row}'] = "Period"
    ws[f'B{row}'] = f"{start_date} to {end_date}"

    row += 2

    summary = sales.aggregate(
    total_receipts=Count('id'),
    net_total=Sum('sub_total'),
    tax_total=Sum('tax_amount'),
    gross_total=Sum('grand_total'),
    paid_total=Sum('amount_paid')
    )
    
    total_receipts = summary.get('total_receipts', 0) or 0
    net_total = float(summary.get('net_total', 0) or 0)
    tax_total = float(summary.get('tax_total', 0) or 0)
    gross_total = float(summary.get('gross_total', 0) or 0)
    paid_total = float(summary.get('paid_total', 0) or 0)
    
    outstanding = gross_total - paid_total
    average_sale = gross_total / total_receipts if total_receipts else 0

    summary_rows = [
        ["Total Receipts", total_receipts],
        ["Net Sales", net_total],
        ["Tax Collected", tax_total],
        ["Gross Sales", gross_total],
        ["Amount Paid", paid_total],
        ["Outstanding Balance", outstanding],
        ["Average Sale", round(average_sale, 2)],
    ]
    
    for item in summary_rows:
        ws.append(item)

    # ==================================================
    # SHEET 2 : SALES BREAKDOWN
    # ==================================================
    
    breakdown_ws = wb.create_sheet(
        "Sales Breakdown",
        1
    )
    
    if days <= 14:
        breakdown_title = "Daily Sales Breakdown"
    elif days <= 90:
        breakdown_title = "Weekly Sales Breakdown"
    else:
        breakdown_title = "Monthly Sales Breakdown"
    
    breakdown_ws.merge_cells('A1:E1')
    breakdown_ws['A1'] = breakdown_title
    breakdown_ws['A1'].font = title_font
    
    breakdown_ws.append([])
    
    breakdown_ws.append([
        "Period",
        "Receipts",
        "Net Sales",
        "Tax",
        "Gross Sales"
    ])
    
    for cell in breakdown_ws[3]:
        cell.font = header_font
        cell.fill = header_fill   

    if days <= 14:

        grouped = (
            sales
            .annotate(
                period=TruncDate('date_added')
            )
            .values('period')
            .annotate(
                receipts=Count('id'),
                net_sales=Sum('sub_total'),
                tax_sales=Sum('tax_amount'),
                gross_sales=Sum('grand_total')
            )
            .order_by('period')
        )

        for row in grouped:
    
            breakdown_ws.append([
                row['period'].strftime('%d %b %Y'),
                row['receipts'],
                float(row['net_sales'] or 0),
                float(row['tax_sales'] or 0),
                float(row['gross_sales'] or 0)
            ])

    elif days <= 90:

        grouped = (
            sales
            .annotate(
                period=TruncWeek('date_added')
            )
            .values('period')
            .annotate(
                receipts=Count('id'),
                net_sales=Sum('sub_total'),
                tax_sales=Sum('tax_amount'),
                gross_sales=Sum('grand_total')
            )
            .order_by('period')
        )

        week_no = 1
    
        for row in grouped:
    
            breakdown_ws.append([
                f"Week {week_no}",
                row['receipts'],
                float(row['net_sales'] or 0),
                float(row['tax_sales'] or 0),
                float(row['gross_sales'] or 0)
            ])
    
            week_no += 1
    else:

        grouped = (
            sales
            .annotate(
                period=TruncMonth('date_added')
            )
            .values('period')
            .annotate(
                receipts=Count('id'),
                net_sales=Sum('sub_total'),
                tax_sales=Sum('tax_amount'),
                gross_sales=Sum('grand_total')
            )
            .order_by('period')
        )

        for row in grouped:
    
            breakdown_ws.append([
                row['period'].strftime('%B %Y'),
                row['receipts'],
                float(row['net_sales'] or 0),
                float(row['tax_sales'] or 0),
                float(row['gross_sales'] or 0)
            ])    
    
        breakdown_ws.append([])
    
        breakdown_ws.append([
            "TOTAL",
            summary['total_receipts'] or 0,
            float(summary['net_total'] or 0),
            float(summary['tax_total'] or 0),
            float(summary['gross_total'] or 0)
        ])
    
    last_row = breakdown_ws.max_row
    
    for cell in breakdown_ws[last_row]:
        cell.font = Font(
            bold=True,
            size=12
        )


    # ==================================================
    # SHEET 2 : PAYMENT ANALYSIS
    # ==================================================

    payment_ws = wb.create_sheet("Payment Analysis")

    payment_ws.append([
        "Payment Status",
        "Transactions",
        "Amount"
    ])

    for cell in payment_ws[1]:
        cell.font = header_font
        cell.fill = header_fill

    for status in ['paid', 'partial', 'unpaid']:

        qs = sales.filter(payment_status=status)

        payment_ws.append([
            status.upper(),
            qs.count(),
            float(
                qs.aggregate(
                    total=Sum('grand_total')
                )['total'] or 0
            )
        ])

    # ==================================================
    # SHEET 3 : CREDIT SALES
    # ==================================================

    credit_ws = wb.create_sheet("Credit Sales")

    credit_ws.append([
        "Receipt",
        "Customer",
        "Date",
        "Grand Total",
        "Paid",
        "Balance",
        "Status"
    ])

    for cell in credit_ws[1]:
        cell.font = header_font
        cell.fill = header_fill

    credit_sales = sales.filter(is_credit=True)

    for sale in credit_sales:

        balance = (
            float(sale.grand_total)
            - float(sale.amount_paid)
        )

        credit_ws.append([
            sale.code,
            str(sale.customer) if sale.customer else "",
            sale.date_added.strftime('%Y-%m-%d'),
            float(sale.grand_total),
            float(sale.amount_paid),
            balance,
            sale.payment_status
        ])

    # ==================================================
    # SHEET 4 : CASHIER PERFORMANCE
    # ==================================================

    cashier_ws = wb.create_sheet("Cashier Performance")

    cashier_ws.append([
        "Cashier",
        "Transactions",
        "Sales"
    ])

    for cell in cashier_ws[1]:
        cell.font = header_font
        cell.fill = header_fill

    cashiers = {}

    for sale in sales:

        cashier = (
            sale.cashier.username
            if sale.cashier
            else "Unknown"
        )

        if cashier not in cashiers:
            cashiers[cashier] = {
                'count': 0,
                'sales': 0
            }

        cashiers[cashier]['count'] += 1
        cashiers[cashier]['sales'] += float(
            sale.grand_total
        )

    for cashier, data in cashiers.items():

        cashier_ws.append([
            cashier,
            data['count'],
            data['sales']
        ])

    # ==================================================
    # SHEET 5 : DETAILED TRANSACTIONS
    # ==================================================

    detail_ws = wb.create_sheet(
        "Detailed Transactions"
    )

    headers = [
        "Date",
        "Receipt",
        "Customer",
        "Cashier",
        "Subtotal",
        "Tax",
        "Grand Total",
        "Amount Paid",
        "Balance",
        "Status"
    ]

    detail_ws.append(headers)

    for cell in detail_ws[1]:
        cell.font = header_font
        cell.fill = header_fill

    for sale in sales:

        balance = (
            float(sale.grand_total)
            - float(sale.amount_paid)
        )

        detail_ws.append([
            sale.date_added.strftime("%Y-%m-%d"),
            sale.code,
            str(sale.customer) if sale.customer else "",
            sale.cashier.username if sale.cashier else "",
            float(sale.sub_total),
            float(sale.tax_amount),
            float(sale.grand_total),
            float(sale.amount_paid),
            balance,
            sale.payment_status
        ])

    # ==================================================
    # AUTO SIZE COLUMNS
    # ==================================================

    for sheet in wb.worksheets:

        for column in sheet.columns:

            max_length = 0

            try:
                column_letter = column[0].column_letter
            except:
                continue

            for cell in column:

                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass

            sheet.column_dimensions[
                column_letter
            ].width = max_length + 5

    response = HttpResponse(
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )

    response[
        'Content-Disposition'
    ] = (
        f'attachment; '
        f'filename="sales_statement_{start_date}_{end_date}.xlsx"'
    )

    wb.save(response)

    return response