"""URL configuration for SchoolFees Manager."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = 'Global Virgins · School Fees Administration'
admin.site.site_title = 'Global Virgins Admin'
admin.site.index_title = 'School finance workspace'

urlpatterns = [
    path('', include('core.urls')),
    path('accounts/', include('accounts.urls')),
    path('students/', include('students.urls')),
    path('fees/', include('fees.urls')),
    path('payments/', include('payments.urls')),
    path('reports/', include('reports.urls')),
    path('parent/', include('parents.urls')),
    path('admin/', admin.site.urls),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
