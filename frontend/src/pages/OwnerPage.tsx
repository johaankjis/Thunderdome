import React, { useCallback, useEffect, useRef, useState } from 'react';
import { KindBanner } from '../components/KindBanner';
import { LoadingState } from '../components/StatusViews';
import {
  ApiError,
  approveExport,
  cancelFight,
  createFight,
  getExportFiles,
  getFight,
  getOwnerExports,
  getOwnerOptions,
  isSampleModeEnabled,
  liftExportHold,
  retryOwnerExport,
  startFight,
} from '../lib/api';
import { audio } from '../lib/audio';
import {
  bugTypeLabel,
  exportStatusLabel,
  fightStageInfo,
  formatLimitMs,
  formatOwnerError,
  formatUtcDate,
  standinScriptLabel,
  workerJobStateLabel,
} from '../lib/format';
import { useOwnerToken } from '../lib/ownerAuth';
import { Link, useRouter } from '../router';
import type { Export, ExportFiles, ExportList, Fight, OwnerOptions, StandinScript } from '../types/api';

const REAL_LIMIT_MS = 600000;
const OWNER_POLL_INTERVAL_MS = 5000;

function ExportReview({ item, token, onApproved, onUnauthorized }: {
  item: Export;
  token: string | null;
  onApproved: (item: Export) => void;
  onUnauthorized: (message: string) => void;
}) {
  const [review, setReview] = useState<ExportFiles | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const complete = review?.files.length === item.files_total;

  async function reviewOrApprove() {
    if (!token || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (review && complete) {
        onApproved(await approveExport(token, item.fight_id, review.manifest_sha256));
      } else {
        setReview(null);
        const loaded = await getExportFiles(token, item.fight_id);
        if (loaded?.fight_id !== item.fight_id || !Array.isArray(loaded.files) ||
            loaded.files.length !== item.files_total ||
            new Set(loaded.files.map((file) => file.name)).size !== item.files_total ||
            !/^[0-9a-f]{64}$/.test(loaded.manifest_sha256) ||
            !loaded.files.some((file) => file.name === 'manifest.json' && file.sha256 === loaded.manifest_sha256) ||
            !loaded.files.every((file) => typeof file.name === 'string' && typeof file.text === 'string' &&
              new TextEncoder().encode(file.text).length === file.size)) {
          throw new Error('Incomplete export files');
        }
        setReview(loaded);
      }
    } catch (err: unknown) {
      setReview(null);
      if (err instanceof ApiError) {
        const message = formatOwnerError(err.status, err.code, err.message);
        if (err.status === 401) {
          onUnauthorized(message);
          return;
        }
        setError(message);
      } else {
        setError(review && complete ? 'Could not approve the export. Review the files again.' : 'Could not load all the files. Try again.');
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="owner-export-review">
      {review && complete ? review.files.map((file) => (
        <div key={file.name}>
          <p><strong>{file.name}</strong> ({file.size} bytes)</p>
          <pre>{file.text}</pre>
        </div>
      )) : null}
      {error ? <p role="alert">{error}</p> : null}
      {item.files_total === 0 ? <p>No files are saved yet.</p> : (
        <button
          type="button"
          className="btn btn--small btn--secondary"
          disabled={!token || busy || review?.approved === true}
          onClick={reviewOrApprove}
        >
          {review?.approved ? 'Already approved' : review && complete
            ? (busy ? 'Approving...' : 'Approve export')
            : (busy ? 'Loading files...' : 'Review files')}
        </button>
      )}
    </div>
  );
}

export function OwnerPage() {
  const { navigate } = useRouter();
  const { token, setToken, forgetToken } = useOwnerToken();
  const tokenOnArrival = useRef(token);
  const sampleMode = isSampleModeEnabled();

  // Sign-in form state
  const [tokenDraft, setTokenDraft] = useState('');
  const [authError, setAuthError] = useState<string | null>(null);
  const [checkingToken, setCheckingToken] = useState(false);
  const checkingTokenRef = useRef(false);

  // Loaded owner data
  const [options, setOptions] = useState<OwnerOptions | null>(null);
  const [exportsData, setExportsData] = useState<ExportList | null>(null);
  const [activeFight, setActiveFight] = useState<Fight | null>(null);
  const [loadingOffice, setLoadingOffice] = useState(false);
  const [officeError, setOfficeError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Stand-in form state
  const [selectedBugId, setSelectedBugId] = useState('');
  const selectedBug = options?.bugs.find((bug) => bug.id === selectedBugId) ?? null;
  const officialBug = selectedBug?.kind === 'official';
  const [scriptA, setScriptA] = useState<StandinScript>('good');
  const [scriptB, setScriptB] = useState<StandinScript>('wrong');
  const [limitSeconds, setLimitSeconds] = useState('60');
  const [startingFight, setStartingFight] = useState(false);
  const startInFlightRef = useRef(false);

  // Real mode second explicit confirmation state
  const [realConfirmOpen, setRealConfirmOpen] = useState(false);
  const [approvedRealFightId, setApprovedRealFightId] = useState<string | null>(null);
  const sawWorkerJobForRef = useRef<string | null>(null);

  // Worker & approval expiry tracking
  const trackedApprovalFightIdRef = useRef<string | null>(null);
  const [expiredApprovalFightId, setExpiredApprovalFightId] = useState<string | null>(null);
  const limitInitializedRef = useRef(false);
  const pollInFlightRef = useRef(false);
  const [isPageVisible, setIsPageVisible] = useState(
    () => typeof document === 'undefined' || document.visibilityState !== 'hidden',
  );

  // Cancel confirmation state
  const [cancelConfirmOpen, setCancelConfirmOpen] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const cancelInFlightRef = useRef(false);

  // Export retry state
  const [retryingExports, setRetryingExports] = useState<Record<string, boolean>>({});
  const retryingExportsRef = useRef<Set<string>>(new Set());
  const [exportError, setExportError] = useState<string | null>(null);

  const syncFormDefaults = useCallback((nextOptions: OwnerOptions) => {
    setSelectedBugId((prev) => {
      if (prev && nextOptions.bugs.some((b) => b.id === prev)) {
        return prev;
      }
      return nextOptions.bugs[0]?.id ?? '';
    });
    if (nextOptions.standin_scripts.length > 0) {
      setScriptA((prev) =>
        nextOptions.standin_scripts.includes(prev)
          ? prev
          : nextOptions.standin_scripts.includes('good')
            ? 'good'
            : nextOptions.standin_scripts[0]!,
      );
      setScriptB((prev) =>
        nextOptions.standin_scripts.includes(prev)
          ? prev
          : nextOptions.standin_scripts.includes('wrong')
            ? 'wrong'
            : nextOptions.standin_scripts[0]!,
      );
    }
    if (!limitInitializedRef.current) {
      limitInitializedRef.current = true;
      setLimitSeconds(String(Math.round(nextOptions.limit_ms.default / 1000)));
    }
  }, []);

  const handleUnauthorized = useCallback(
    (message: string) => {
      forgetToken();
      limitInitializedRef.current = false;
      sawWorkerJobForRef.current = null;
      trackedApprovalFightIdRef.current = null;
      setOptions(null);
      setExportsData(null);
      setActiveFight(null);
      setApprovedRealFightId(null);
      setExpiredApprovalFightId(null);
      setRealConfirmOpen(false);
      setCancelConfirmOpen(false);
      setActionError(null);
      setOfficeError(null);
      setExportError(null);
      setAuthError(message);
    },
    [forgetToken],
  );

  const syncActiveFightAndApproval = useCallback(
    async (nextOptions: OwnerOptions, activeToken: string, signal?: AbortSignal) => {
      const workerJob = nextOptions.worker?.job ?? null;
      if (workerJob !== null) {
        sawWorkerJobForRef.current = workerJob.fight_id;
        setApprovedRealFightId(null);
        if (workerJob.state === 'queued') {
          trackedApprovalFightIdRef.current = workerJob.fight_id;
          setExpiredApprovalFightId((prev) => (prev === workerJob.fight_id ? null : prev));
        } else {
          trackedApprovalFightIdRef.current = null;
          setExpiredApprovalFightId(null);
        }
      } else if (sawWorkerJobForRef.current !== null) {
        sawWorkerJobForRef.current = null;
        setApprovedRealFightId(null);
      }

      if (nextOptions.active_fight_id) {
        try {
          const fight = await getFight(nextOptions.active_fight_id, signal);
          if (signal?.aborted) {
            return;
          }
          setActiveFight(fight);
          if (fight.status === 'pending' && fight.stage === 'preparing') {
            trackedApprovalFightIdRef.current = fight.id;
          } else if (fight.status === 'running' || fight.status === 'grading') {
            trackedApprovalFightIdRef.current = null;
            setExpiredApprovalFightId(null);
          } else if (fight.status === 'pending' && fight.stage === null) {
            trackedApprovalFightIdRef.current = null;
            setApprovedRealFightId((prev) => (prev === fight.id ? null : prev));
            setExpiredApprovalFightId(fight.id);
          }
        } catch {
          if (!signal?.aborted) {
            setActiveFight(null);
          }
        }
        return;
      }

      if (!signal?.aborted) {
        setActiveFight(null);
      }

      if (!workerJob && trackedApprovalFightIdRef.current !== null) {
        const checkFightId = trackedApprovalFightIdRef.current;
        trackedApprovalFightIdRef.current = null;
        try {
          const fight = await getFight(checkFightId, signal);
          if (signal?.aborted) {
            return;
          }
          if (fight.status === 'pending' && fight.stage === null) {
            setApprovedRealFightId((prev) => (prev === fight.id ? null : prev));
            setExpiredApprovalFightId(fight.id);
          } else if (
            activeToken &&
            (fight.status === 'finished' || fight.status === 'no_contest')
          ) {
            getOwnerExports(activeToken, signal)
              .then((data) => {
                if (!signal?.aborted) {
                  setExportsData(data);
                }
              })
              .catch(() => {
                // Ignore background export refresh failure.
              });
          }
        } catch {
          // Ignore transient lookup failure after active_fight_id clears.
        }
      }
    },
    [],
  );

  const loadOfficeData = useCallback(
    async (activeToken: string, signal?: AbortSignal) => {
      setLoadingOffice(true);
      setOfficeError(null);
      setExportError(null);
      try {
        const nextOptions = await getOwnerOptions(activeToken, signal);
        if (signal?.aborted) {
          return;
        }
        setOptions(nextOptions);
        syncFormDefaults(nextOptions);

        const exportsPromise = getOwnerExports(activeToken, signal)
          .then((data) => {
            if (!signal?.aborted) {
              setExportsData(data);
            }
          })
          .catch((err: unknown) => {
            if (signal?.aborted) {
              return;
            }
            if (err instanceof ApiError && err.status === 401) {
              handleUnauthorized(formatOwnerError(err.status, err.code, err.message));
              return;
            }
            if (err instanceof ApiError) {
              setExportError(formatOwnerError(err.status, err.code, err.message));
            } else {
              setExportError('Could not load the exports list.');
            }
          });

        const activeFightPromise = syncActiveFightAndApproval(nextOptions, activeToken, signal);

        await Promise.all([exportsPromise, activeFightPromise]);
      } catch (err: unknown) {
        if (signal?.aborted) {
          return;
        }
        if (err instanceof ApiError) {
          const message = formatOwnerError(err.status, err.code, err.message);
          if (err.status === 401) {
            handleUnauthorized(message);
            return;
          }
          setOfficeError(message);
        } else {
          setOfficeError('Could not load owner options. Try again.');
        }
      } finally {
        if (!signal?.aborted) {
          setLoadingOffice(false);
        }
      }
    },
    [handleUnauthorized, syncActiveFightAndApproval, syncFormDefaults],
  );

  const pollOfficeData = useCallback(
    async (activeToken: string, signal?: AbortSignal) => {
      if (
        pollInFlightRef.current ||
        startInFlightRef.current ||
        cancelInFlightRef.current ||
        checkingTokenRef.current
      ) {
        return;
      }
      pollInFlightRef.current = true;
      try {
        const nextOptions = await getOwnerOptions(activeToken, signal);
        if (signal?.aborted) {
          return;
        }
        setOptions(nextOptions);
        syncFormDefaults(nextOptions);
        await syncActiveFightAndApproval(nextOptions, activeToken, signal);
      } catch (err: unknown) {
        if (signal?.aborted) {
          return;
        }
        if (err instanceof ApiError && err.status === 401) {
          handleUnauthorized(formatOwnerError(err.status, err.code, err.message));
        }
      } finally {
        pollInFlightRef.current = false;
      }
    },
    [handleUnauthorized, syncActiveFightAndApproval, syncFormDefaults],
  );

  // Load once on arrival: sample data, or live data when the token is still in memory. This must not
  // depend on `options`, because loading them would then cancel the rest of the same load.
  useEffect(() => {
    const controller = new AbortController();
    if (sampleMode) {
      loadOfficeData('', controller.signal);
    } else if (tokenOnArrival.current !== null) {
      loadOfficeData(tokenOnArrival.current, controller.signal);
    }
    return () => {
      controller.abort();
    };
  }, [sampleMode, loadOfficeData]);

  useEffect(() => {
    const onVisibilityChange = () => {
      setIsPageVisible(document.visibilityState !== 'hidden');
    };
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => {
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, []);

  const hasOpenWorkerJob = Boolean(options?.worker?.job) || approvedRealFightId !== null;
  const shouldPollOwner =
    !sampleMode &&
    token !== null &&
    options !== null &&
    (hasOpenWorkerJob || (isPageVisible && options.active_fight_id !== null));

  // While nothing is open, look again only when the page comes back into view. Asking all the time would
  // keep td-ref awake, and that costs money.
  const idleToken = !sampleMode && options !== null && !shouldPollOwner ? token : null;
  const wasVisibleRef = useRef(isPageVisible);
  useEffect(() => {
    const cameBack = isPageVisible && !wasVisibleRef.current;
    wasVisibleRef.current = isPageVisible;
    if (cameBack && idleToken) {
      void pollOfficeData(idleToken);
    }
  }, [isPageVisible, idleToken, pollOfficeData]);

  useEffect(() => {
    if (!shouldPollOwner || !token) {
      return;
    }
    const controller = new AbortController();
    const timer = setInterval(() => {
      void pollOfficeData(token, controller.signal);
    }, OWNER_POLL_INTERVAL_MS);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [shouldPollOwner, token, pollOfficeData]);

  const handleUnlockSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (checkingTokenRef.current) {
      return;
    }
    const candidate = tokenDraft.trim();
    if (!candidate) {
      setAuthError('Enter the owner token to continue.');
      return;
    }

    checkingTokenRef.current = true;
    setCheckingToken(true);
    setAuthError(null);
    setActionError(null);
    setActionNotice(null);

    try {
      const nextOptions = await getOwnerOptions(candidate);
      setToken(candidate);
      setTokenDraft('');
      setOptions(nextOptions);
      syncFormDefaults(nextOptions);

      // Load exports and active fight after token check succeeds.
      getOwnerExports(candidate)
        .then((data) => {
          setExportsData(data);
        })
        .catch((err: unknown) => {
          if (err instanceof ApiError && err.status === 401) {
            handleUnauthorized(formatOwnerError(err.status, err.code, err.message));
            return;
          }
          if (err instanceof ApiError) {
            setExportError(formatOwnerError(err.status, err.code, err.message));
          } else {
            setExportError('Could not load the exports list.');
          }
        });

      if (nextOptions.active_fight_id || nextOptions.worker?.job) {
        void syncActiveFightAndApproval(nextOptions, candidate);
      } else {
        setActiveFight(null);
      }
    } catch (err: unknown) {
      forgetToken();
      if (err instanceof ApiError) {
        setAuthError(formatOwnerError(err.status, err.code, err.message));
      } else {
        setAuthError('Could not check the owner token. Try again.');
      }
    } finally {
      checkingTokenRef.current = false;
      setCheckingToken(false);
    }
  };

  const handleForgetToken = () => {
    forgetToken();
    limitInitializedRef.current = false;
    sawWorkerJobForRef.current = null;
    trackedApprovalFightIdRef.current = null;
    setTokenDraft('');
    setOptions(null);
    setExportsData(null);
    setActiveFight(null);
    setApprovedRealFightId(null);
    setExpiredApprovalFightId(null);
    setAuthError(null);
    setOfficeError(null);
    setActionError(null);
    setActionNotice(null);
    setExportError(null);
    setRealConfirmOpen(false);
    setCancelConfirmOpen(false);
  };

  const handleStartStandin = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (sampleMode || !token || !options || startInFlightRef.current) {
      return;
    }
    if (!options.a || !options.b) {
      setActionError('Stand-in fighter settings are missing from the server options.');
      return;
    }
    if (!selectedBugId) {
      setActionError('Pick a bug before starting a fight.');
      return;
    }

    const parsedSeconds = Number(limitSeconds);
    const limitMs = Math.round(parsedSeconds * 1000);
    if (
      !Number.isFinite(parsedSeconds) ||
      limitMs < options.limit_ms.min ||
      limitMs > options.limit_ms.max
    ) {
      setActionError(
        `Time limit must be between ${Math.ceil(options.limit_ms.min / 1000)} and ${Math.floor(options.limit_ms.max / 1000)} seconds.`,
      );
      return;
    }

    // This click also lets the sound of the fight start. After the wait below it would be too late.
    audio.begin();
    startInFlightRef.current = true;
    setStartingFight(true);
    setActionError(null);
    setActionNotice(null);
    setExpiredApprovalFightId(null);

    try {
      const created = await createFight(token, {
        bug_id: selectedBugId,
        kind: 'sample',
        limit_ms: limitMs,
        a: options.a,
        b: options.b,
        standin: { a: scriptA, b: scriptB },
      });
      await startFight(token, created.id);
      trackedApprovalFightIdRef.current = created.id;
      navigate(`/fights/${encodeURIComponent(created.id)}`);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        const message = formatOwnerError(err.status, err.code, err.message);
        if (err.status === 401) {
          handleUnauthorized(message);
          return;
        }
        setActionError(message);
      } else {
        setActionError('Could not start the sample fight. Try again.');
      }
      loadOfficeData(token);
    } finally {
      startInFlightRef.current = false;
      setStartingFight(false);
    }
  };

  const handleConfirmRealStart = async () => {
    if (sampleMode || !token || !options || startInFlightRef.current) {
      return;
    }
    if (!options.a || !options.b) {
      setActionError('Real fighter settings are missing from the server options.');
      return;
    }
    if (!selectedBug) {
      setActionError('Pick a bug before starting a real fight.');
      return;
    }

    // This click also lets the sound of the fight start. After the wait below it would be too late.
    audio.begin();
    startInFlightRef.current = true;
    setStartingFight(true);
    setActionError(null);
    setActionNotice(null);
    setExpiredApprovalFightId(null);

    try {
      const created = await createFight(token, {
        bug_id: selectedBug.id,
        kind: selectedBug.kind,
        limit_ms: REAL_LIMIT_MS,
        a: options.a,
        b: options.b,
      });
      await startFight(token, created.id);
      setRealConfirmOpen(false);
      if (options.worker) {
        sawWorkerJobForRef.current = null;
        trackedApprovalFightIdRef.current = created.id;
        setApprovedRealFightId(created.id);
        await loadOfficeData(token);
      } else {
        navigate(`/fights/${encodeURIComponent(created.id)}`);
      }
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        const message = formatOwnerError(err.status, err.code, err.message);
        if (err.status === 401) {
          handleUnauthorized(message);
          return;
        }
        setActionError(message);
      } else {
        setActionError('Could not start the real fight. Try again.');
      }
      setRealConfirmOpen(false);
      loadOfficeData(token);
    } finally {
      startInFlightRef.current = false;
      setStartingFight(false);
    }
  };

  const handleConfirmCancelActive = async () => {
    if (sampleMode || !token || !options?.active_fight_id || cancelInFlightRef.current) {
      return;
    }
    cancelInFlightRef.current = true;
    setCancelling(true);
    setActionError(null);
    setActionNotice(null);

    try {
      const updated = await cancelFight(token, options.active_fight_id);
      trackedApprovalFightIdRef.current = null;
      sawWorkerJobForRef.current = null;
      setApprovedRealFightId(null);
      setActiveFight(updated);
      setCancelConfirmOpen(false);
      setActionNotice('Cancel requested. Both fighters are being cleaned up.');
      loadOfficeData(token);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        const message = formatOwnerError(err.status, err.code, err.message);
        if (err.status === 401) {
          handleUnauthorized(message);
          return;
        }
        setActionError(message);
      } else {
        setActionError('Could not cancel the active fight. Try again.');
      }
    } finally {
      cancelInFlightRef.current = false;
      setCancelling(false);
    }
  };

  const handleRetryExport = async (fightId: string) => {
    if (sampleMode || !token || retryingExportsRef.current.has(fightId)) {
      return;
    }
    retryingExportsRef.current.add(fightId);
    setRetryingExports((prev) => ({ ...prev, [fightId]: true }));
    setExportError(null);
    setActionNotice(null);

    try {
      const updated = await retryOwnerExport(token, fightId);
      setExportsData((prev) => {
        if (!prev) {
          return prev;
        }
        return {
          ...prev,
          exports: prev.exports.map((item) => (item.fight_id === fightId ? updated : item)),
        };
      });
      setActionNotice(`Queued export for ${fightId} again.`);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        const message = formatOwnerError(err.status, err.code, err.message);
        if (err.status === 401) {
          handleUnauthorized(message);
          return;
        }
        setExportError(message);
      } else {
        setExportError('Could not retry that export. Try again.');
      }
    } finally {
      retryingExportsRef.current.delete(fightId);
      setRetryingExports((prev) => ({ ...prev, [fightId]: false }));
    }
  };

  const handleLiftHold = async (fightId: string) => {
    if (sampleMode || !token) {
      return;
    }
    setExportError(null);
    setActionNotice(null);
    try {
      setExportsData(await liftExportHold(token, fightId));
      setActionNotice(`Exports are no longer held by ${fightId}.`);
    } catch (err: unknown) {
      if (err instanceof ApiError) {
        const message = formatOwnerError(err.status, err.code, err.message);
        if (err.status === 401) {
          handleUnauthorized(message);
          return;
        }
        setExportError(message);
      } else {
        setExportError('Could not lift the hold. Try again.');
      }
    }
  };

  const isUnlocked = sampleMode || token !== null;
  const activeStage = activeFight ? fightStageInfo(activeFight.stage, activeFight.status) : null;
  const isActiveFightExpiredApproval =
    activeFight !== null && activeFight.status === 'pending' && activeFight.stage === null;
  const hasBlockingActiveFight =
    options !== null && options.active_fight_id !== null && !isActiveFightExpiredApproval;
  const realWorkerCommandFightId =
    options?.worker && options.live_mode === 'real'
      ? options.worker.job
        ? options.worker.job.state === 'queued'
          ? options.worker.job.fight_id
          : null
        : approvedRealFightId
      : null;

  return (
    <div className="owner-page">
      <header className="page-header">
        <p className="hero-kicker">Santa&apos;s Workshop: Owner Controls</p>
        <h1 className="poster-title">Promoter's Office</h1>
        <p className="page-intro">
          Start or cancel live fights and check Box exports. Your owner token stays in memory for
          this tab only and is never saved to storage, cookies, or the address bar.
        </p>
        <p className="owner-preview-link">
          <Link to="/preview">Open the synthetic arena preview</Link>: every ring state with made-up
          data. It calls no API and starts nothing.
        </p>
      </header>

      {sampleMode ? (
        <div className="kind-banner kind-banner--sample" role="note">
          <span className="kind-banner__tag">SAMPLE PREVIEW</span>
          <div className="kind-banner__body">
            <strong className="kind-banner__headline">
              Sample data mode is on without a server
            </strong>
            <span className="kind-banner__detail">
              Showing example options from contracts/examples/owner-options.json and exports from
              contracts/examples/exports.json. Connect to a live server to start fights, cancel
              fights, or retry exports.
            </span>
          </div>
        </div>
      ) : null}

      {!isUnlocked ? (
        <section className="owner-card" aria-labelledby="owner-auth-heading">
          <h2 id="owner-auth-heading" className="section-heading">
            Sign in with owner token
          </h2>
          <p className="owner-card__note">
            The token is checked with the server and kept only in page memory. Closing or reloading
            this tab clears it.
          </p>

          <form className="owner-form" onSubmit={handleUnlockSubmit} noValidate>
            <div className="form-field">
              <label htmlFor="owner-token-input" className="form-label">
                Owner token
              </label>
              <input
                id="owner-token-input"
                name="owner_token"
                type="password"
                autoComplete="off"
                spellCheck={false}
                className="form-input"
                value={tokenDraft}
                onChange={(e) => setTokenDraft(e.target.value)}
                disabled={checkingToken}
                required
              />
            </div>

            {authError ? (
              <div className="owner-alert owner-alert--error" role="alert">
                {authError}
              </div>
            ) : null}

            <div className="owner-form__actions">
              <button type="submit" className="btn btn--gold" disabled={checkingToken}>
                {checkingToken ? 'Checking token...' : 'Unlock office'}
              </button>
            </div>
          </form>
        </section>
      ) : (
        <>
          <div className="owner-session-bar">
            <span className="owner-session-bar__status">
              {sampleMode
                ? 'Viewing sample owner options (no token required in sample mode)'
                : 'Owner token active in memory only'}
            </span>
            <div className="owner-session-bar__actions">
              {!sampleMode && token ? (
                <button
                  type="button"
                  className="btn btn--small btn--secondary"
                  onClick={() => loadOfficeData(token)}
                  disabled={loadingOffice}
                >
                  {loadingOffice ? 'Refreshing...' : 'Refresh'}
                </button>
              ) : null}
              {!sampleMode ? (
                <button
                  type="button"
                  className="btn btn--small btn--primary"
                  onClick={handleForgetToken}
                >
                  Forget token
                </button>
              ) : null}
            </div>
          </div>

          {officeError ? (
            <div className="owner-alert owner-alert--error" role="alert">
              <p>{officeError}</p>
              {token ? (
                <button
                  type="button"
                  className="btn btn--small btn--secondary"
                  onClick={() => loadOfficeData(token)}
                >
                  Retry
                </button>
              ) : null}
            </div>
          ) : null}

          {actionError ? (
            <div className="owner-alert owner-alert--error" role="alert">
              {actionError}
            </div>
          ) : null}

          {actionNotice ? (
            <div className="owner-alert owner-alert--ok" role="status">
              {actionNotice}
            </div>
          ) : null}

          {expiredApprovalFightId ? (
            <div className="owner-alert owner-alert--error" role="status">
              {`Approval expired for fight ${expiredApprovalFightId} before the worker picked it up. Nothing ran. Create and start a new fight below when ready.`}
            </div>
          ) : null}

          {loadingOffice && options === null ? (
            <LoadingState message="Loading promoter options..." />
          ) : options ? (
            <div className="owner-sections">
              {options.worker ? (
                <section
                  className="owner-card owner-worker-card"
                  aria-labelledby="worker-status-heading"
                >
                  <div className="owner-worker-head">
                    <h2 id="worker-status-heading" className="section-heading">
                      ZimaOS Worker
                    </h2>
                    <span
                      className={`export-pill ${
                        options.worker.connected ? 'export-pill--done' : 'export-pill--queued'
                      }`}
                    >
                      {options.worker.connected
                        ? 'ZimaOS worker connected'
                        : 'ZimaOS worker not connected'}
                    </span>
                  </div>

                  <dl className="metric-list owner-worker-metrics">
                    <div className="metric-list__row">
                      <dt>Last heard from</dt>
                      <dd className="tabular mono">
                        {options.worker.last_seen_at
                          ? formatUtcDate(options.worker.last_seen_at)
                          : 'Not heard from yet'}
                      </dd>
                    </div>
                    <div className="metric-list__row">
                      <dt>Open job</dt>
                      <dd>
                        {options.worker.job ? (
                          <>
                            <Link
                              to={`/fights/${encodeURIComponent(options.worker.job.fight_id)}`}
                              className="mono"
                            >
                              {options.worker.job.fight_id}
                            </Link>
                            {' — '}
                            <span>{workerJobStateLabel(options.worker.job)}</span>
                          </>
                        ) : approvedRealFightId ? (
                          <>
                            <Link
                              to={`/fights/${encodeURIComponent(approvedRealFightId)}`}
                              className="mono"
                            >
                              {approvedRealFightId}
                            </Link>
                            {' — '}
                            <span>Waiting for pickup (approval expires after 10 minutes)</span>
                          </>
                        ) : (
                          'None'
                        )}
                      </dd>
                    </div>
                  </dl>

                  {!options.worker.connected &&
                  (options.worker.job ? options.worker.job.state === 'queued' : approvedRealFightId !== null) ? (
                    <p className="owner-exports-note" role="status">
                      Start the worker on ZimaOS, or this approval expires.
                    </p>
                  ) : null}

                  {realWorkerCommandFightId ? (
                    <div className="owner-worker-command" role="status">
                      <p className="owner-worker-command__label">
                        Run on ZimaOS for fight{' '}
                        <strong className="mono">{realWorkerCommandFightId}</strong>:
                      </p>
                      <code className="owner-worker-command__code mono">
                        {`scripts/worker/start --real ${realWorkerCommandFightId}`}
                      </code>
                    </div>
                  ) : null}
                </section>
              ) : null}

              {options.active_fight_id !== null ? (
                <section
                  className="owner-card owner-card--active"
                  aria-labelledby="active-fight-heading"
                >
                  <h2 id="active-fight-heading" className="section-heading">
                    Active Fight
                  </h2>
                  <p className="owner-active-id">
                    Fight ID: <strong className="mono">{options.active_fight_id}</strong>
                  </p>
                  {activeFight ? (
                    <p className="owner-card__note">
                      <strong>{activeFight.bug.title}</strong> ({activeFight.corners.a.tool_name}{' '}
                      vs {activeFight.corners.b.tool_name})
                      {activeStage
                        ? `. Stage: ${activeStage.label}. ${activeStage.description}`
                        : isActiveFightExpiredApproval
                          ? '. Approval expired before pickup. Nothing ran.'
                          : ''}
                    </p>
                  ) : null}

                  <div className="owner-form__actions">
                    <Link
                      to={`/fights/${encodeURIComponent(options.active_fight_id)}`}
                      className="btn btn--gold"
                    >
                      Open live fight
                    </Link>

                    {!sampleMode &&
                    !isActiveFightExpiredApproval &&
                    activeStage?.code !== 'stopping' &&
                    !cancelConfirmOpen ? (
                      <button
                        type="button"
                        className="btn btn--danger"
                        onClick={() => {
                          setActionError(null);
                          setCancelConfirmOpen(true);
                        }}
                        disabled={cancelling}
                      >
                        Cancel active fight
                      </button>
                    ) : null}
                  </div>

                  {cancelConfirmOpen && !sampleMode ? (
                    <div className="owner-confirm-box" role="region" aria-label="Confirm cancel">
                      <p className="owner-confirm-box__text">
                        Stop fight <span className="mono">{options.active_fight_id}</span>? Both
                        fighters will be cleaned up before it ends as a no contest.
                      </p>
                      <div className="owner-form__actions">
                        <button
                          type="button"
                          className="btn btn--danger"
                          onClick={handleConfirmCancelActive}
                          disabled={cancelling}
                        >
                          {cancelling ? 'Stopping...' : 'Confirm cancel'}
                        </button>
                        <button
                          type="button"
                          className="btn btn--secondary"
                          onClick={() => setCancelConfirmOpen(false)}
                          disabled={cancelling}
                        >
                          Keep running
                        </button>
                      </div>
                    </div>
                  ) : null}
                </section>
              ) : null}

              <section className="owner-card" aria-labelledby="live-mode-heading">
                <h2 id="live-mode-heading" className="section-heading">
                  Live Fight Controls
                </h2>

                {options.live_mode === 'off' ? (
                  <div className="owner-mode-off" role="note">
                    <p className="owner-mode-off__headline">
                      Live fights are off on this server.
                    </p>
                    <p className="owner-card__note">
                      This server only serves recorded fights and replays. No new fights can be
                      started here.
                    </p>
                  </div>
                ) : options.live_mode === 'standin' ? (
                  <div className="owner-mode-standin">
                    <KindBanner kind="sample" />
                    <p className="owner-card__note">
                      Stand-in mode runs local scripted stand-in tools only. Everything started here
                      is <strong>SAMPLE DATA</strong>, never a real AI fight or an official record.
                    </p>

                    <form className="owner-form" onSubmit={handleStartStandin} noValidate>
                      <div className="form-field">
                        <label htmlFor="owner-bug-select" className="form-label">
                          Bug (sample data)
                        </label>
                        <select
                          id="owner-bug-select"
                          className="form-input"
                          value={selectedBugId}
                          onChange={(e) => setSelectedBugId(e.target.value)}
                          disabled={startingFight || options.bugs.length === 0}
                        >
                          {options.bugs.map((bug) => (
                            <option key={bug.id} value={bug.id}>
                              {bug.title} ({bugTypeLabel(bug.type)})
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="owner-form-row">
                        <div className="form-field">
                          <label htmlFor="owner-script-a" className="form-label">
                            Corner A stand-in script ({options.a?.tool_name ?? 'Sample Tool A'})
                          </label>
                          <select
                            id="owner-script-a"
                            className="form-input"
                            value={scriptA}
                            onChange={(e) => setScriptA(e.target.value as StandinScript)}
                            disabled={startingFight}
                          >
                            {options.standin_scripts.map((script) => (
                              <option key={script} value={script}>
                                {standinScriptLabel(script)}
                              </option>
                            ))}
                          </select>
                        </div>

                        <div className="form-field">
                          <label htmlFor="owner-script-b" className="form-label">
                            Corner B stand-in script ({options.b?.tool_name ?? 'Sample Tool B'})
                          </label>
                          <select
                            id="owner-script-b"
                            className="form-input"
                            value={scriptB}
                            onChange={(e) => setScriptB(e.target.value as StandinScript)}
                            disabled={startingFight}
                          >
                            {options.standin_scripts.map((script) => (
                              <option key={script} value={script}>
                                {standinScriptLabel(script)}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      <div className="form-field">
                        <label htmlFor="owner-limit-seconds" className="form-label">
                          Time limit (seconds)
                        </label>
                        <input
                          id="owner-limit-seconds"
                          type="number"
                          className="form-input"
                          min={Math.ceil(options.limit_ms.min / 1000)}
                          max={Math.floor(options.limit_ms.max / 1000)}
                          step={1}
                          value={limitSeconds}
                          onChange={(e) => setLimitSeconds(e.target.value)}
                          disabled={startingFight}
                        />
                        <p className="form-hint">
                          Allowed range: {Math.ceil(options.limit_ms.min / 1000)} to{' '}
                          {Math.floor(options.limit_ms.max / 1000)} seconds.
                        </p>
                      </div>

                      <div className="owner-form__actions">
                        <button
                          type="submit"
                          className="btn btn--gold"
                          disabled={
                            sampleMode ||
                            startingFight ||
                            hasBlockingActiveFight ||
                            options.bugs.length === 0
                          }
                        >
                          {startingFight
                            ? 'Starting sample fight...'
                            : 'Create and start sample fight'}
                        </button>
                      </div>

                      {sampleMode ? (
                        <p className="form-hint">
                          Sample preview only: connect to a running server to start a stand-in
                          fight.
                        </p>
                      ) : hasBlockingActiveFight ? (
                        <p className="form-hint">
                          Wait for the active fight to end or cancel it before starting another.
                        </p>
                      ) : null}
                    </form>
                  </div>
                ) : (
                  <div className="owner-mode-real">
                    <KindBanner kind={officialBug ? 'official' : 'experiment'} />

                    <div className="owner-warning-box" role="note">
                      <strong>
                        {officialBug ? 'Real mode: official fight' : 'Real mode: unscored setup test'}
                      </strong>
                      <p>
                        This runs real coding tools using Johaan's AI subscriptions.{' '}
                        {officialBug
                          ? 'It is scored under scoring version 1 and counts on the official scoreboard.'
                          : 'It is an unscored setup test, not an official fight, and does not count on the official scoreboard.'}
                      </p>
                    </div>

                    <dl className="metric-list owner-real-summary">
                      <div className="metric-list__row">
                        <dt>Red Corner A</dt>
                        <dd>
                          <strong>{options.a?.tool_name ?? 'Not configured'}</strong>{' '}
                          {options.a ? <span className="mono">({options.a.tool})</span> : null}
                        </dd>
                      </div>
                      <div className="metric-list__row">
                        <dt>Blue Corner B</dt>
                        <dd>
                          <strong>{options.b?.tool_name ?? 'Not configured'}</strong>{' '}
                          {options.b ? <span className="mono">({options.b.tool})</span> : null}
                        </dd>
                      </div>
                      <div className="metric-list__row">
                        <dt>Time limit</dt>
                        <dd className="tabular mono">
                          Fixed 10 minutes ({formatLimitMs(REAL_LIMIT_MS)})
                        </dd>
                      </div>
                      <div className="metric-list__row">
                        <dt>Fight kind</dt>
                        <dd>
                          {officialBug ? 'Official fight (scored)' : 'Unscored setup test (experiment)'}
                        </dd>
                      </div>
                    </dl>

                    <div className="owner-form">
                      <div className="form-field">
                        <label htmlFor="owner-real-bug-select" className="form-label">
                          {officialBug ? 'Bug for official fight' : 'Bug for setup test'}
                        </label>
                        <select
                          id="owner-real-bug-select"
                          className="form-input"
                          value={selectedBugId}
                          onChange={(e) => {
                            setSelectedBugId(e.target.value);
                            setRealConfirmOpen(false);
                          }}
                          disabled={startingFight || options.bugs.length === 0}
                        >
                          {options.bugs.map((bug) => (
                            <option key={bug.id} value={bug.id}>
                              {bug.title} ({bugTypeLabel(bug.type)})
                            </option>
                          ))}
                        </select>
                      </div>

                      {!realConfirmOpen ? (
                        <div className="owner-form__actions">
                          <button
                            type="button"
                            className="btn btn--gold"
                            onClick={() => {
                              setActionError(null);
                              setRealConfirmOpen(true);
                            }}
                            disabled={
                              sampleMode ||
                              startingFight ||
                              hasBlockingActiveFight ||
                              options.bugs.length === 0
                            }
                          >
                            {officialBug ? 'Start official fight' : 'Start real setup test'}
                          </button>
                        </div>
                      ) : (
                        <div
                          className="owner-confirm-box"
                          role="region"
                          aria-labelledby="real-confirm-heading"
                        >
                          <h3 id="real-confirm-heading" className="owner-confirm-box__title">
                            {officialBug ? 'Confirm official fight' : 'Confirm real setup test'}
                          </h3>
                          <p className="owner-confirm-box__text">
                            Confirm that you want to start{' '}
                            {officialBug ? 'a scored official fight' : 'an unscored setup test'} on{' '}
                            <strong>{selectedBug?.title ?? selectedBugId}</strong> with{' '}
                            <strong>{options.a?.tool_name ?? 'Corner A'}</strong> vs{' '}
                            <strong>{options.b?.tool_name ?? 'Corner B'}</strong> and a fixed 10
                            minute limit. This uses Johaan's AI subscriptions.
                            {options.worker
                              ? ' This approves one single run, it expires after 10 minutes if not picked up, and ZimaOS must also be started for this fight.'
                              : ''}
                          </p>
                          <div className="owner-form__actions">
                            <button
                              type="button"
                              className="btn btn--danger"
                              onClick={handleConfirmRealStart}
                              disabled={startingFight}
                            >
                              {startingFight
                                ? 'Starting...'
                                : officialBug
                                  ? 'Confirm and start official fight'
                                  : 'Confirm and start setup test'}
                            </button>
                            <button
                              type="button"
                              className="btn btn--secondary"
                              onClick={() => setRealConfirmOpen(false)}
                              disabled={startingFight}
                            >
                              Go back
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </section>

              <section className="owner-card owner-card--gifts" aria-labelledby="exports-heading">
                <p className="hero-kicker">The gift-wrapping station</p>
                <h2 id="exports-heading" className="section-heading">
                  Box Exports
                </h2>

                {exportError ? (
                  <div className="owner-alert owner-alert--error" role="alert">
                    {exportError}
                  </div>
                ) : null}

                {exportsData === null ? (
                  <p className="owner-card__note">Loading export queue...</p>
                ) : (
                  <>
                    {!exportsData.connected ? (
                      <p className="owner-exports-note" role="note">
                        Box export is not connected on this server yet. Finished genuine fights wait
                        in the queue until the connector is configured.
                      </p>
                    ) : (
                      <p className="owner-card__note">
                        Box export connector is connected. Finished official fights and setup tests
                        upload after you approve their files.
                      </p>
                    )}

                    {exportsData.held_by.map((fightId) => (
                      <div key={fightId} className="owner-alert owner-alert--error" role="alert">
                        <p>
                          All exports are on hold. The output of {fightId} may hold a login. Check
                          its run folder, and replace the login if it leaked.
                        </p>
                        <button
                          type="button"
                          className="btn btn--small btn--secondary"
                          disabled={sampleMode}
                          onClick={() => handleLiftHold(fightId)}
                        >
                          I checked it, allow exports
                        </button>
                      </div>
                    ))}

                    {exportsData.exports.length === 0 ? (
                      <p className="owner-card__note">No exports in the queue yet.</p>
                    ) : (
                      <div className="table-scroll">
                        <table className="record-table exports-table">
                          <thead>
                            <tr>
                              <th scope="col">Fight</th>
                              <th scope="col">Status</th>
                              <th scope="col">Files</th>
                              <th scope="col">Attempts</th>
                              <th scope="col">Last error</th>
                              <th scope="col">Finished</th>
                              <th scope="col">Action</th>
                            </tr>
                          </thead>
                          <tbody>
                            {exportsData.exports.map((item) => {
                              const isRetrying = Boolean(retryingExports[item.fight_id]);
                              const waitingForApproval = !item.approved &&
                                (item.status === 'queued' || item.status === 'failed');
                              const canRetry = item.status === 'failed' ||
                                (item.status === 'queued' && item.files_total === 0);
                              return (
                                <tr key={item.fight_id}>
                                  <th scope="row" className="mono">
                                    <span
                                      className={`gift-parcel gift-parcel--${item.status}`}
                                      aria-hidden="true"
                                    />
                                    <Link to={`/fights/${encodeURIComponent(item.fight_id)}`}>
                                      {item.fight_id}
                                    </Link>
                                  </th>
                                  <td>
                                    <span className={`export-pill export-pill--${item.status}`}>
                                      {waitingForApproval ? 'Waiting for your approval' : exportStatusLabel(item.status)}
                                    </span>
                                  </td>
                                  <td className="tabular mono" data-label="Files">
                                    {item.files_done} / {item.files_total}
                                  </td>
                                  <td className="tabular mono" data-label="Attempts">{item.attempts}</td>
                                  <td className="export-error-cell" data-label="Last error">
                                    {item.last_error ?? 'None'}
                                  </td>
                                  <td className="tabular" data-label="Finished">
                                    {item.finished_at
                                      ? formatUtcDate(item.finished_at)
                                      : 'Not finished'}
                                  </td>
                                  <td>
                                    {waitingForApproval ? (
                                      <ExportReview
                                        item={item}
                                        token={sampleMode ? null : token}
                                        onUnauthorized={handleUnauthorized}
                                        onApproved={(updated) => setExportsData((prev) => prev && ({
                                          ...prev,
                                          exports: prev.exports.map((row) => row.fight_id === updated.fight_id ? updated : row),
                                        }))}
                                      />
                                    ) : null}
                                    {canRetry ? (
                                      <button
                                        type="button"
                                        className="btn btn--small btn--secondary"
                                        onClick={() => handleRetryExport(item.fight_id)}
                                        disabled={sampleMode || isRetrying}
                                      >
                                        {isRetrying ? 'Retrying...' : 'Retry'}
                                      </button>
                                    ) : !waitingForApproval ? (
                                      <span className="export-action-none">None</span>
                                    ) : null}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
              </section>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
