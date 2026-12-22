/* Small replacements for what WordPress did with its own scripts. */
(function () {
	// Facebook feed: refresh "2 Monate zuvor" from the post time, as the page may be days old.
	var units = [
		[31536000, 'Jahr', 'Jahre'], [2592000, 'Monat', 'Monate'], [604800, 'Woche', 'Wochen'],
		[86400, 'Tag', 'Tage'], [3600, 'Stunde', 'Stunden'], [60, 'Minute', 'Minuten'], [1, 'Sekunde', 'Sekunden']
	];
	document.querySelectorAll('.fts-jal-fb-post-time[data-time]').forEach(function (el) {
		var t = Date.parse(el.getAttribute('data-time').replace(/([+-]\d\d)(\d\d)$/, '$1:$2'));
		if (isNaN(t)) { return; }
		var s = Math.floor((Date.now() - t) / 1000);
		for (var i = 0; i < units.length; i++) {
			if (s >= units[i][0]) {
				var n = Math.floor(s / units[i][0]);
				el.textContent = n + ' ' + (n === 1 ? units[i][1] : units[i][2]) + ' zuvor';
				return;
			}
		}
		el.textContent = 'gerade eben';
	});

	// Facebook feed: a click on a video preview replaces it with the Facebook player (as the plugin did).
	document.querySelectorAll('.fts-jal-fb-vid-picture[data-embed]').forEach(function (el) {
		el.addEventListener('click', function () {
			if (el.classList.contains('fts-iframe-loaded')) { return; }
			var w = parseInt(el.getAttribute('data-width'), 10) || 560, h = parseInt(el.getAttribute('data-height'), 10) || 315;
			el.classList.add('fts-iframe-loaded', 'fts-vid-div');
			el.classList.remove('fts-jal-fb-vid-picture');
			el.querySelector('img').style.display = 'none';
			var box = document.createElement('div');
			box.className = 'fts-greater-than-width-height fts-fb-video-on-page';
			var f = document.createElement('iframe');
			f.src = el.getAttribute('data-embed') + '&autoplay=true';
			f.setAttribute('frameborder', '0');
			f.setAttribute('allowfullscreen', '');
			f.setAttribute('allow', 'autoplay; encrypted-media; picture-in-picture');
			f.style.background = 'none';
			box.style.width = f.style.width = w + 'px';
			box.style.height = f.style.height = h + 'px';
			box.style.maxWidth = f.style.maxWidth = '100%';
			box.appendChild(f);
			el.insertBefore(box, el.firstChild);
		});
	});

	// File block: show the inline PDF preview where the browser can display PDFs
	// (what the WordPress "core/file" view script does).
	if (navigator.pdfViewerEnabled) {
		document.querySelectorAll('.wp-block-file__embed[hidden]').forEach(function (el) {
			el.removeAttribute('hidden');
		});
	}
})();
