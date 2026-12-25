from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import staff_permission_required
from .forms import StudentForm
from .models import Student


@staff_permission_required('students.view_student')
def student_list(request):
    students = Student.objects.all()
    query = request.GET.get('q', '').strip()
    status = request.GET.get('status', '').strip()
    grade = request.GET.get('class_or_grade', '').strip()

    if query:
        students = students.filter(
            Q(student_id__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(other_names__icontains=query)
            | Q(guardian_name__icontains=query)
        )
    if status in Student.Status.values:
        students = students.filter(status=status)
    if grade:
        students = students.filter(class_or_grade=grade)

    classes = Student.objects.order_by('class_or_grade').values_list('class_or_grade', flat=True).distinct()
    page = Paginator(students, 25).get_page(request.GET.get('page'))
    return render(request, 'students/student_list.html', {
        'page': page,
        'students': page.object_list,
        'query': query,
        'status_filter': status,
        'grade_filter': grade,
        'classes': classes,
        'statuses': Student.Status.choices,
    })


@staff_permission_required('students.view_student')
def student_detail(request, pk):
    student = get_object_or_404(Student, pk=pk)
    invoices = student.invoices.select_related('academic_year', 'term').order_by('-created_at')
    payments = student.payments.select_related('account').order_by('-received_at')
    return render(request, 'students/student_detail.html', {
        'student': student,
        'invoices': invoices,
        'payments': payments,
    })


@staff_permission_required('students.add_student')
def student_create(request):
    form = StudentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        student = form.save()
        messages.success(request, f'{student.full_name} was registered.')
        return redirect('students:detail', pk=student.pk)
    return render(request, 'students/student_form.html', {'form': form, 'heading': 'Register student'})


@staff_permission_required('students.change_student')
def student_update(request, pk):
    student = get_object_or_404(Student, pk=pk)
    form = StudentForm(request.POST or None, instance=student)
    if request.method == 'POST' and form.is_valid():
        student = form.save()
        messages.success(request, f'{student.full_name}’s record was updated.')
        return redirect('students:detail', pk=student.pk)
    return render(request, 'students/student_form.html', {
        'form': form,
        'student': student,
        'heading': 'Edit student',
    })
