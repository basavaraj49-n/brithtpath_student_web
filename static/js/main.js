document.addEventListener('DOMContentLoaded', () => {
  const menuButton = document.querySelector('.mobile-menu');
  const navigation = document.querySelector('.main-nav');
  menuButton?.addEventListener('click', () => {
    const expanded = menuButton.getAttribute('aria-expanded') === 'true';
    menuButton.setAttribute('aria-expanded', String(!expanded));
    navigation?.classList.toggle('open', !expanded);
  });

  document.querySelectorAll('[data-dismiss]').forEach((button) => {
    button.addEventListener('click', () => button.closest('.flash')?.remove());
  });

  const canvas = document.getElementById('performanceChart');
  if (canvas && window.Chart) {
    const labels = JSON.parse(canvas.dataset.labels || '[]');
    const values = JSON.parse(canvas.dataset.values || '[]');
    new Chart(canvas, {
      type: 'line',
      data: { labels, datasets: [{ label: 'Quiz score (%)', data: values, borderColor: '#1769c2', backgroundColor: 'rgba(23,105,194,.12)', fill: true, tension: .32, pointRadius: 4, pointBackgroundColor: '#7456c8' }] },
      options: { responsive: true, maintainAspectRatio: false, scales: { y: { min: 0, max: 100, ticks: { stepSize: 20 } } }, plugins: { legend: { display: false } } }
    });
  }
  const topicCanvas = document.getElementById('topicChart');
  if (topicCanvas && window.Chart) {
    const labels = JSON.parse(topicCanvas.dataset.labels || '[]');
    const values = JSON.parse(topicCanvas.dataset.values || '[]');
    new Chart(topicCanvas, {
      type: 'bar',
      data: { labels, datasets: [{ label: 'Latest score (%)', data: values, backgroundColor: values.map(v => v < 60 ? '#e5a84b' : v < 80 ? '#8b79d6' : '#4b9b80'), borderRadius: 7 }] },
      options: { responsive: true, maintainAspectRatio: false, scales: { y: { min: 0, max: 100, ticks: { stepSize: 20 } } }, plugins: { legend: { display: false } } }
    });
  }
});
