(function () {
  const track = document.getElementById('bitesize-featured-track');
  if (!track) return;

  const controls = document.querySelector('.bitesize-carousel-controls');
  const buttons = controls.querySelectorAll('button[data-carousel-direction]');
  const updateControls = () => {
    buttons[0].disabled = track.scrollLeft <= 1;
    buttons[1].disabled = track.scrollLeft + track.clientWidth >= track.scrollWidth - 1;
  };

  buttons.forEach((button) => {
    button.addEventListener('click', () => {
      const card = track.querySelector('.bitesize-carousel-card');
      const gap = parseFloat(getComputedStyle(track).columnGap) || 0;
      const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      track.scrollBy({ left: Number(button.dataset.carouselDirection) * (card.offsetWidth + gap), behavior: reducedMotion ? 'instant' : 'smooth' });
    });
  });
  controls.hidden = false;
  track.addEventListener('scroll', updateControls, { passive: true });
  window.addEventListener('resize', updateControls);
  updateControls();
})();
