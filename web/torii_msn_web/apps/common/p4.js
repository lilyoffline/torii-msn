/* Torii Messenger apps: talking to the other person through Messenger (its "P4" activity API on
   window.external). Messenger calls the page's global Channel_<Event>() functions; this turns them into
   P4.onStart / P4.onData / P4.onLeft. Opened outside Messenger, it's a local game for two on one screen
   (P4.local), so the pages can be tried in any browser. ES3/ES5 only: Messenger's built-in Internet Explorer. */
var P4 = (function () {
	var ext = null, started = false;
	try {
		if (window.external && window.external.Channel) ext = window.external;
	} catch (e) { ext = null; }

	var api = {
		local: !ext,
		onStart: function () { },
		onData: function (text) { },
		onLeft: function () { },
		// The person who sent the invitation goes first in round one.
		isInviter: function () {
			if (!ext) return true;
			try { return ext.Users.Me == ext.Users.Inviter; } catch (e) { return true; }
		},
		myName: function () { return api.name(true); },
		theirName: function () { return api.name(false); },
		name: function (me) {
			if (!ext) return me ? 'Player 1' : 'Player 2';
			try {
				var users = ext.Users, mine = users.Me;
				if (me) return mine.Name;
				for (var i = 0; i < users.Count; i++) if (users.Item(i) != mine) return users.Item(i).Name;
			} catch (e) { }
			return me ? 'You' : 'Them';
		},
		email: function (me) {
			try {
				var users = ext.Users, mine = users.Me;
				if (me) return mine.Email;
				for (var i = 0; i < users.Count; i++) if (users.Item(i) != mine) return users.Item(i).Email;
			} catch (e) { }
			return '';
		},
		send: function (text) {
			if (ext) {
				try { ext.Channel.SendData(String(text)); } catch (e) { }
			}
		},
		close: function () { try { ext.CloseApp(); } catch (e) { } }
	};

	function start() {
		if (started) return;
		started = true;
		api.onStart();
	}

	// Messenger's events, by name.
	window.Channel_OnRemoteAppLoaded = start;
	window.Channel_OnDataReceived = function () {
		var data = '';
		try { data = String(ext.Channel.Data); } catch (e) { }
		api.onData(data);
	};
	window.Channel_OnRemoteAppClosed = function () { api.onLeft(); };
	window.Channel_OnTypeChanged = function () {
		try { if (ext.Channel.Type == 2) api.onLeft(); } catch (e) { }
	};

	api.ready = function () {
		if (ext) {
			try { ext.Channel.Initialize(); } catch (e) { start(); }
		} else {
			start();
		}
	};
	return api;
})();
