// Loaded into KWin while a game runs, to open its windows on the chosen
// display.  RomMArcade fills in the three names and answers which windows are
// the game's, by process id.
(function () {
    const wanted = "@OUTPUT@";
    const seen = new Set();

    function place(window) {
        const output = workspace.screens.find((screen) => screen.name === wanted);
        if (output && window.output !== output) {
            workspace.sendClientToScreen(window, output);
        }
    }

    // An emulator can ask for its old screen again just after it is moved, and
    // once more as it goes fullscreen, so it is held for a while after both.
    // Later moves are the player's, as is any move by hand.
    function hold(window) {
        let until = Date.now() + 10000;
        let waiting = !window.fullScreen;
        const again = new QTimer();
        again.singleShot = true;
        again.interval = 100;
        again.timeout.connect(() => {
            if (!window.deleted && Date.now() < until) {
                place(window);
            }
        });
        window.outputChanged.connect(() => again.start());
        window.fullScreenChanged.connect(() => {
            if (waiting && window.fullScreen) {
                waiting = false;
                until = Math.max(until, Date.now() + 2000);
            }
            again.start();
        });
        window.interactiveMoveResizeStarted.connect(() => {
            waiting = false;
            until = 0;
        });
        place(window);
    }

    function added(window) {
        if (!window.normalWindow && !window.dialog) {
            return;
        }
        callDBus("@SERVICE@", "@PATH@", "org.rommarcade.Placement", "Owns",
            String(window.pid), (owned) => {
                if (!owned || window.deleted || seen.has(String(window.internalId))) {
                    return;
                }
                seen.add(String(window.internalId));
                hold(window);
            });
    }

    // Plasma 6 names; Plasma 5 has neither and is left alone.
    if (workspace.windowAdded && workspace.screens) {
        workspace.windowAdded.connect(added);
        workspace.windowList().forEach(added);
    }
})();
