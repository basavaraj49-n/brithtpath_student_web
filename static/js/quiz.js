document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('quizForm');
  if (!form) return;
  const cards = [...form.querySelectorAll('[data-question]')];
  const currentLabel = document.getElementById('currentQuestion');
  const progress = document.getElementById('quizProgress');
  let current = 0;
  const show = (index) => {
    current = Math.max(0, Math.min(index, cards.length - 1));
    cards.forEach((card, i) => { card.hidden = i !== current; });
    currentLabel.textContent = `Question ${current + 1} of ${cards.length}`;
    progress.style.width = `${((current + 1) / cards.length) * 100}%`;
    document.getElementById('previousQuestion').disabled = current === 0;
    document.getElementById('nextQuestion').hidden = current === cards.length - 1;
    document.getElementById('submitQuiz').hidden = current !== cards.length - 1;
  };
  document.getElementById('previousQuestion').addEventListener('click', () => show(current - 1));
  document.getElementById('nextQuestion').addEventListener('click', () => {
    if (!cards[current].querySelector('input:checked')) {
      cards[current].querySelector('.question-feedback').textContent = 'Select one answer to continue.';
      return;
    }
    cards[current].querySelector('.question-feedback').textContent = '';
    show(current + 1);
  });
  cards.forEach(card => card.querySelectorAll('input').forEach(input => input.addEventListener('change', () => {
    card.querySelector('.question-feedback').textContent = '';
  })));
  form.addEventListener('submit', (event) => {
    const missing = cards.findIndex(card => !card.querySelector('input:checked'));
    if (missing !== -1) {
      event.preventDefault();
      show(missing);
      cards[missing].querySelector('.question-feedback').textContent = 'Choose an answer before submitting.';
      return;
    }
    if (!window.confirm('Submit this quiz and see your results? You cannot edit this attempt afterward.')) event.preventDefault();
  });
  show(0);
});
