document.addEventListener('DOMContentLoaded', () => {
  if (!window.Chart) return;
  const makeChart = (id, type, title, color) => {
    const canvas = document.getElementById(id);
    if (!canvas) return;
    const labels = JSON.parse(canvas.dataset.labels || '[]');
    const values = JSON.parse(canvas.dataset.values || '[]');
    new Chart(canvas, {
      type,
      data: { labels, datasets: [{ label: title, data: values, borderColor: color,
        backgroundColor: type === 'line' ? 'rgba(37,99,235,.12)' : color,
        fill: type === 'line', tension: .3, borderRadius: 7, pointRadius: 3 }] },
      options: { responsive: true, maintainAspectRatio: false,
        scales: { y: { min: 0, max: 100, ticks: { callback: (value) => `${value}%` } } },
        plugins: { legend: { display: false } } }
    });
  };
  makeChart('subjectPerformanceChart', 'bar', 'Average percentage', '#2563eb');
  makeChart('topicAccuracyChart', 'bar', 'Topic percentage', '#7c3aed');
  makeChart('attemptHistoryChart', 'line', 'Quiz percentage', '#2563eb');
});
