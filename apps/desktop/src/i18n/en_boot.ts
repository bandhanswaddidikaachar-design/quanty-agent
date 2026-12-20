import type { Translations } from './types'

// The boot screen's copy (including the update-hold screen), composed by en.ts.
export const enBoot = {
  boot: {
    ready: 'Quanty Desktop is ready',
    loadingDesktopHeadline: 'Loading the desktop app...',
    loadingSubtitle: 'It opens here as soon as your agent is ready. This can take a moment.',
    desktopBootFailedWithMessage: message => `Desktop boot failed: ${message}`,
    steps: {
      connectingGateway: 'Connecting live desktop gateway',
      loadingSettings: 'Loading Quanty settings',
      loadingSessions: 'Loading recent sessions',
      retryingRemoteBackend: 'Reconnecting to the remote Quanty backend…',
      startingDesktopConnection: 'Starting desktop connection',
      startingHermesDesktop: 'Starting Quanty Desktop…'
    },
    // The Webapp's boot copy: a browser tab does not name the Desktop app (lib/boot-copy).
    webapp: {
      ready: 'Quanty is ready',
      loadingHeadline: 'Loading the web app...',
      steps: {
        startingConnection: 'Starting connection',
        startingHermes: 'Starting Quanty…'
      }
    },
    errors: {
      backgroundExited:
        'The service that runs your chats closed unexpectedly. Restart it to keep going — your chats and settings are safe.',
      backgroundExitedDuringStartup: 'Quanty stopped right after it started.',
      backendStopped: 'Quanty stopped working in the background',
      restartHermes: 'Restart Quanty',
      openLogs: 'Open logs',
      desktopBootFailed: "Quanty couldn't start",
      gatewayConnectionLost: 'Quanty lost its connection',
      gatewayConnectionLostDetail:
        'Still trying to reconnect. You can keep reading and drafting. If this keeps up, reconnect now or check your connection settings.',
      reconnectNow: 'Reconnect now',
      connectionSettings: 'Connection settings',
      gatewaySignInRequired: 'Your remote Quanty signed you out',
      gatewaySignInRequiredDetail: 'Sign in again to reconnect. Your chats and settings are safe.',
      signInAgain: 'Sign in again',
      ipcBridgeUnavailable: "Quanty Desktop couldn't talk to its own background layer. Restart the app."
    },
    // Plain causes for a local backend boot failure (`classifyBootFailure`);
    // the raw output stays behind "Show recent logs".
    causes: {
      exitedEarly: "Quanty' background service stopped right after starting.",
      timedOut: "Quanty' background service didn't answer in time.",
      permission: "Quanty couldn't write to its data folder (permission problem).",
      diskFull: 'The disk is full, so Quanty could not start.',
      portInUse: 'Another program is using the network port Quanty needs.',
      installMissing: "Part of Quanty' installation is missing. Choose Repair install to put it back."
    },
    failure: {
      title: "Quanty couldn't start",
      description:
        "Quanty' background service didn't come up. Try one of the recovery steps below. Nothing here deletes your chats or settings.",
      details: 'Details',
      remoteTitle: 'Remote gateway sign-in required',
      remoteDescription:
        'Your remote gateway session has expired. Sign in again to reconnect. Nothing here deletes your chats or settings.',
      webappTitle: 'Sign in to Quanty',
      webappDescription: 'Run hermes webapp on this computer to sign this browser in.',
      retry: 'Retry',
      repairInstall: 'Repair install',
      useLocalGateway: 'Use local gateway',
      gatewaySettings: 'Gateway settings',
      back: 'Back',
      openLogs: 'Open logs',
      repairHint: 'Repair re-runs the installer and can take a few minutes on a fresh machine.',
      bundledReinstallHint:
        'This bundled install can’t repair itself from inside the app — reinstall the app to restore its backend.',
      reinstallApp: 'Reinstall the app',
      remoteSignInHint: signInLabel =>
        `Signs out of the saved remote browser session, then opens ${signInLabel}. Use local gateway to switch to the bundled backend instead.`,
      signOutAndSignIn: 'Sign out & sign in',
      remoteFailureHint: 'Check the gateway URL and sign-in under Gateway settings, or switch to the local gateway.',
      cloudDownTitle: 'Quantrinity Cloud agent is down',
      cloudDownDescription:
        'The Quantrinity-managed cloud agent this gateway connects to is returning a server error. It cannot be restarted from here — check its status, switch to the local gateway, or get support.',
      cloudDownHint:
        'The buttons below open the Quantrinity Portal (instance status and controls) and our Discord for support.',
      cloudDownCheckPortal: 'Check Portal status',
      cloudDownDiscord: 'Get help on Discord',
      hideRecentLogs: 'Hide recent logs',
      showRecentLogs: 'Show recent logs',
      signedInTitle: 'Signed in',
      signedInMessage: 'Reconnecting to the remote gateway…',
      signInIncompleteTitle: 'Sign-in incomplete',
      signInIncompleteMessage: 'The login window closed before authentication finished.',
      browserSignInIncompleteMessage: 'Sign-in was not completed in the browser.',
      signInFailed: 'Sign-in failed',
      signInToRemoteGateway: 'Sign in to remote gateway',
      signInWithProvider: provider => `Sign in with ${provider}`,
      identityProvider: 'your identity provider'
    },
    updateHold: {
      title: 'An earlier update still holds Quanty',
      titleUnverified: "Quanty can't confirm the last update finished",
      description:
        "Quanty is holding off on starting so it can't load files an update may still be changing. It starts by itself as soon as the hold ends.",
      heldByProcess: pid =>
        `The update (process ${pid}) exited, but a process it started still holds the Quanty install.`,
      heldUnknown: 'An update exited, but a process it started still holds the Quanty install.',
      unverified: "The update helper couldn't check who owns the Quanty install right now. Quanty keeps checking.",
      since: time => `Waiting since ${time}`,
      lastChecked: time => `Last checked ${time}`,
      recoveryHint:
        'This usually clears in a few minutes. If it does not: quit Quanty, end leftover git or hermes processes (or restart the computer), then open Quanty again.',
      checkAgain: 'Check again',
      quit: 'Quit Quanty',
      openLogs: 'Open logs',
      startAnyway: 'Start anyway…',
      confirmTitle: 'Start Quanty while the update still holds it?',
      confirmBody:
        "The leftover update process may still be changing Quanty' files. Starting now can load a half-updated install, which may not work until you run the update again. Quanty records this choice in its log and leaves the update marker in place.",
      confirmKeepWaiting: 'Keep waiting',
      confirmStart: 'Start anyway',
      startAnywayRefused: 'What holds the install changed before Quanty could start. Review it and try again.'
    },
    crashNotice: {
      rendererTitle: 'Quanty reloaded its window',
      rendererMessage: reason =>
        `The window stopped unexpectedly (Chromium reported: ${reason}) and Quanty reloaded it. Chats saved before then are kept.`,
      killedHint:
        '“killed” means something outside the window ended it — often the system reclaiming memory, but it can be another program too.',
      uncleanTitle: "Quanty didn't close normally last time",
      uncleanMessage:
        'Quanty last stopped without a normal quit — for example a crash, a force-quit, the system ending it when memory ran low, or the computer shutting down. Chats saved before then are kept; a reply that was still in progress may be incomplete.',
      nextSteps:
        'If this happens again, open the logs or run hermes debug share --local in a terminal. Review the report and remove private details before sharing it with support. This notice sends nothing.',
      openLogs: 'Open logs',
      getHelp: 'Get help'
    }
  }
} satisfies Pick<Translations, 'boot'>
