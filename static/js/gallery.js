/* Lightbox for the photo albums: click a thumbnail; arrows, swipe, Esc. */
(function () {
	var links = Array.prototype.slice.call(document.querySelectorAll('.gallery-grid a'));
	if (!links.length) return;
	var box = document.createElement('div'), cur = 0, startX = null;
	box.className = 'lb';
	box.hidden = true;
	box.setAttribute('role', 'dialog');
	box.setAttribute('aria-modal', 'true');
	box.innerHTML = '<img alt=""><button class="lb-prev" aria-label="Vorheriges Foto">‹</button>' +
		'<button class="lb-next" aria-label="Nächstes Foto">›</button><button class="lb-close" aria-label="Schließen">×</button>' +
		'<div class="lb-count"></div>';
	document.body.appendChild(box);
	var img = box.querySelector('img'), count = box.querySelector('.lb-count');

	function preload(i) { if (links[i]) { new Image().src = links[i].href; } }
	function show(i) {
		cur = (i + links.length) % links.length;
		img.src = links[cur].href;
		img.alt = links[cur].querySelector('img').alt;
		count.textContent = (cur + 1) + ' / ' + links.length;
		preload((cur + 1) % links.length);
		preload((cur - 1 + links.length) % links.length);
		if (history.replaceState) history.replaceState(null, '', '#' + (cur + 1));
	}
	function open(i) { box.hidden = false; document.body.classList.add('lb-open'); show(i); box.querySelector('.lb-close').focus(); }
	function close() {
		box.hidden = true; document.body.classList.remove('lb-open'); img.removeAttribute('src');
		if (history.replaceState) history.replaceState(null, '', location.pathname);
		links[cur].focus();
	}
	links.forEach(function (a, i) {
		a.addEventListener('click', function (e) { if (e.ctrlKey || e.metaKey || e.shiftKey) return; e.preventDefault(); open(i); });
	});
	box.querySelector('.lb-prev').addEventListener('click', function (e) { e.stopPropagation(); show(cur - 1); });
	box.querySelector('.lb-next').addEventListener('click', function (e) { e.stopPropagation(); show(cur + 1); });
	box.querySelector('.lb-close').addEventListener('click', close);
	box.addEventListener('click', function (e) { if (e.target === box) close(); });
	img.addEventListener('click', function () { show(cur + 1); });
	document.addEventListener('keydown', function (e) {
		if (box.hidden) return;
		if (e.key === 'Escape') close();
		else if (e.key === 'ArrowLeft') show(cur - 1);
		else if (e.key === 'ArrowRight' || e.key === ' ') { e.preventDefault(); show(cur + 1); }
	});
	box.addEventListener('touchstart', function (e) { startX = e.touches[0].clientX; }, { passive: true });
	box.addEventListener('touchend', function (e) {
		if (startX === null) return;
		var dx = e.changedTouches[0].clientX - startX;
		startX = null;
		if (Math.abs(dx) > 40) show(cur + (dx < 0 ? 1 : -1));
	});
	var m = location.hash.match(/^#(\d+)$/);
	if (m && links[m[1] - 1]) open(m[1] - 1);
})();
