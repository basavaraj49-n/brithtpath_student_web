document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('registrationForm');
  if (!form) return;
  const department = document.getElementById('departmentSelect');
  const course = document.getElementById('courseSelect');
  const specialization = document.getElementById('specializationSelect');
  const year = document.getElementById('academicYearSelect');
  const semester = document.getElementById('semesterSelect');

  function fill(select, placeholder, rows, label) {
    select.replaceChildren(new Option(placeholder, ''));
    rows.forEach((row) => select.add(new Option(label(row), row.id)));
    select.disabled = rows.length === 0;
    select.value = '';
  }

  function clearFromCourse() {
    fill(course, 'Choose a department first', [], () => '');
    fill(specialization, 'Choose a course first', [], () => '');
    fill(year, 'Choose a course first', [], () => '');
    fill(semester, 'Choose an academic year first', [], () => '');
    specialization.required = false;
  }

  async function options(params) {
    const query = new URLSearchParams(params);
    const response = await fetch(`/api/academic-options?${query}`, { headers: { Accept: 'application/json' } });
    if (!response.ok) throw new Error('Academic options could not be loaded.');
    return response.json();
  }

  async function loadSemesters() {
    fill(semester, 'Choose an academic year first', [], () => '');
    if (!department.value || !course.value || !year.value) return;
    try {
      const data = await options({ department_id: department.value, course_id: course.value,
        specialization_id: specialization.value, academic_year_id: year.value });
      fill(semester, 'Choose semester', data.semesters,
        (item) => `${item.semester_name} · ${item.semester_number}`);
    } catch (error) {
      fill(semester, 'Could not load semesters', [], () => '');
    }
  }

  department.addEventListener('change', async () => {
    clearFromCourse();
    if (!department.value) return;
    try {
      const data = await options({ department_id: department.value });
      fill(course, 'Choose course', data.courses, (item) => `${item.name} (${item.code})`);
    } catch (error) {
      fill(course, 'Could not load courses', [], () => '');
    }
  });

  course.addEventListener('change', async () => {
    fill(specialization, 'Choose specialization', [], () => '');
    fill(year, 'Choose academic year', [], () => '');
    fill(semester, 'Choose an academic year first', [], () => '');
    specialization.required = false;
    if (!course.value) return;
    try {
      const data = await options({ department_id: department.value, course_id: course.value });
      fill(specialization, data.specializations.length ? 'Choose specialization / branch' : 'No specialization required',
        data.specializations, (item) => item.name);
      specialization.required = data.specializations.length > 0;
      fill(year, 'Choose academic year', data.academic_years, (item) => item.year_name);
    } catch (error) {
      fill(specialization, 'Could not load options', [], () => '');
      fill(year, 'Could not load options', [], () => '');
    }
  });

  specialization.addEventListener('change', loadSemesters);
  year.addEventListener('change', loadSemesters);
});
