using System;
using System.Collections;
using System.Runtime.InteropServices;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

[DefaultExecutionOrder(-400)]
public sealed class CoCreationStagePlayController : MonoBehaviour
{
    private const string DefaultBackendBaseUrl =
        PublicEndpointResolver.ProductionOrigin + "/cocreation";
    private const int CompletionSubmitMaxAttempts = 2;
    private const int CompletionRequestTimeoutSeconds = 5;
    private const float CompletionRetryDelaySeconds = 0.5f;

    [SerializeField] private string backendBaseUrl = DefaultBackendBaseUrl;
    [SerializeField] private int requestTimeoutSeconds = 10;

    [Header("Playtest HUD")]
    [SerializeField] private GameObject playtestHudRoot;
    [SerializeField] private Button returnToLabButton;
    [SerializeField] private Text controlsHintText;

    private LevelData levelData;
    private LevelLoader levelLoader;
    private LevelManager levelManager;
    private LevelSolver levelSolver;
    private bool isPlaytestActive;
    private bool levelReady;
    private bool completed;
    private bool returning;
    private bool firstMoveRecorded;
    private float firstMoveAt;
    private float completedDuration;
    private int moveCount;
    private int pushCount;
    private int restartCount;
    private int minimumMoves = -1;
    private int minimumPushes = -1;

#if UNITY_WEBGL && !UNITY_EDITOR
    [DllImport("__Internal")]
    private static extern void SokobanNavigateCurrentPage(string url);

    [DllImport("__Internal")]
    private static extern void SokobanReturnToCoCreationLab(string status);
#endif

    private void Awake()
    {
        if (!CoCreationPlayContext.IsActive)
        {
            if (playtestHudRoot != null)
            {
                playtestHudRoot.SetActive(false);
            }
            enabled = false;
            return;
        }

        isPlaytestActive = true;
        if (playtestHudRoot != null)
        {
            playtestHudRoot.SetActive(false);
        }

        backendBaseUrl = PublicEndpointResolver.ResolveCoCreationBaseUrl(
            backendBaseUrl
        );
        ResolveReferences();

        if (levelLoader != null)
        {
            levelLoader.deferLoadToExternalController = true;
        }

        if (levelManager != null)
        {
            levelManager.BeginExternalInitialLoadingTransition();
            levelManager.LevelSolved += HandleLevelSolved;
            levelManager.CompletionTransitionRequested += HandleCompletionTransition;
        }

        LevelStudyRecorder.PlayerMoveRecorded += HandlePlayerMove;
        LevelStudyRecorder.LevelRestarted += HandleRestart;
    }

    private IEnumerator Start()
    {
        if (returning)
        {
            yield break;
        }

        if (!CoCreationPlayContext.IsActive)
        {
            HandleLoadFailure("No valid co-creation Play context was found.");
            yield break;
        }

        OnlineSceneUi.EnsureEventSystem();
        if (returnToLabButton != null)
        {
            returnToLabButton.onClick.RemoveListener(BeginAbandonAndReturn);
            returnToLabButton.onClick.AddListener(BeginAbandonAndReturn);
            returnToLabButton.interactable = false;
        }

        ResolveReferences();

        if (levelData == null || levelLoader == null || levelManager == null || levelSolver == null)
        {
            HandleLoadFailure(
                "The selected Stage cannot be loaded because scene references are missing."
            );
            yield break;
        }

        if (!TryValidateRows(CoCreationPlayContext.Rows, out string validationError))
        {
            HandleLoadFailure(validationError);
            yield break;
        }

        levelData.rows = CloneRows(CoCreationPlayContext.Rows);
        levelSolver.levelData = levelData;
        levelSolver.maxSearchStates = 300000;

        int searchedStates = 0;
        if (!levelSolver.ParseLevel()
            || !levelSolver.CanSolve(out searchedStates, out minimumMoves, out minimumPushes))
        {
            HandleLoadFailure(
                "Unity could not verify this Stage. searchedStates=" + searchedStates
            );
            yield break;
        }

        yield return levelManager.FadeToBlackForExternalInitialLoad();
        if (returning)
        {
            yield break;
        }

        levelLoader.levelData = levelData;
        levelLoader.LoadLevel();
        yield return levelManager.FadeFromBlackAfterExternalInitialLoad(false);
        if (returning)
        {
            yield break;
        }

        levelReady = true;
        levelManager.SetExternalRestartAllowed(true);
        levelManager.SetExternalPlayerInputEnabled(true);
        if (levelManager.blackPanel != null)
        {
            levelManager.blackPanel.raycastTarget = false;
        }
        OnlineSceneUi.ConfigureRaycastTargets();
        if (controlsHintText != null)
        {
            controlsHintText.text = "WASD / ARROWS MOVE  |  R RESTART  |  ESC EXIT";
        }
        if (returnToLabButton != null)
        {
            returnToLabButton.interactable = true;
        }
        if (playtestHudRoot != null)
        {
            playtestHudRoot.SetActive(true);
        }
        StartCoroutine(SendMetrics("start"));
    }

    private void Update()
    {
        if (levelReady && !completed && !returning && Input.GetKeyDown(KeyCode.Escape))
        {
            BeginAbandonAndReturn();
        }
    }

    [UnityEngine.Scripting.Preserve]
    public void ReceiveBrowserReturnToLab(string _unused = "")
    {
        if (completed || returning)
        {
            return;
        }

        BeginAbandonAndReturn();
    }

    private void BeginAbandonAndReturn()
    {
        if (completed || returning)
        {
            return;
        }

        returning = true;
        if (returnToLabButton != null)
        {
            returnToLabButton.interactable = false;
        }
        if (levelManager != null)
        {
            levelManager.SetExternalPlayerInputEnabled(false);
            levelManager.SetExternalRestartAllowed(false);
        }

        StartCoroutine(AbandonAndReturnRoutine());
    }

    private IEnumerator AbandonAndReturnRoutine()
    {
        bool submitted = false;
        yield return SendMetrics(
            "abandon",
            CompletionRequestTimeoutSeconds,
            "abandoned",
            success => submitted = success
        );
        NavigateToLab(submitted ? "" : "sync_failed");
    }

    private void OnDestroy()
    {
        if (returnToLabButton != null)
        {
            returnToLabButton.onClick.RemoveListener(BeginAbandonAndReturn);
        }

        if (!isPlaytestActive)
        {
            return;
        }

        if (levelManager != null)
        {
            levelManager.LevelSolved -= HandleLevelSolved;
            levelManager.CompletionTransitionRequested -= HandleCompletionTransition;
        }

        LevelStudyRecorder.PlayerMoveRecorded -= HandlePlayerMove;
        LevelStudyRecorder.LevelRestarted -= HandleRestart;
    }

    private void HandlePlayerMove(bool pushedBox)
    {
        if (!levelReady || completed || returning)
        {
            return;
        }

        if (!firstMoveRecorded)
        {
            firstMoveRecorded = true;
            firstMoveAt = Time.realtimeSinceStartup;
        }

        moveCount++;

        if (pushedBox)
        {
            pushCount++;
        }

        if (moveCount % 10 == 0)
        {
            StartCoroutine(SendMetrics("progress"));
        }
    }

    private void HandleRestart()
    {
        if (!levelReady || completed || returning)
        {
            return;
        }

        restartCount++;
        StartCoroutine(SendMetrics("progress"));
    }

    private void HandleLevelSolved(LevelManager manager)
    {
        if (!levelReady || completed)
        {
            return;
        }

        completed = true;
        completedDuration = GetActiveDuration();
        if (manager != null)
        {
            manager.SetExternalRestartAllowed(false);
        }
    }

    private void HandleCompletionTransition(LevelManager manager)
    {
        manager.MarkCompletionTransitionHandled();

        if (returning)
        {
            return;
        }

        returning = true;
        if (returnToLabButton != null)
        {
            returnToLabButton.interactable = false;
        }
        manager.SetExternalRestartAllowed(false);
        manager.SetExternalPlayerInputEnabled(false);
        StartCoroutine(CompleteAndReturnRoutine());
    }

    private IEnumerator CompleteAndReturnRoutine()
    {
        bool submitted = false;

        for (int attempt = 1; attempt <= CompletionSubmitMaxAttempts; attempt++)
        {
            yield return SendMetrics(
                "complete",
                CompletionRequestTimeoutSeconds,
                "completed",
                success => submitted = success
            );

            if (submitted)
            {
                break;
            }

            if (attempt < CompletionSubmitMaxAttempts)
            {
                yield return new WaitForSecondsRealtime(
                    CompletionRetryDelaySeconds
                );
            }
        }

        NavigateToLab(submitted ? "" : "sync_failed");
    }

    private void HandleLoadFailure(string message)
    {
        Debug.LogError("CoCreationStagePlayController: " + message);

        if (levelManager != null)
        {
            levelManager.SetExternalRestartAllowed(false);
            levelManager.SetExternalPlayerInputEnabled(false);
        }

        if (returning)
        {
            return;
        }

        returning = true;
        StartCoroutine(ReturnAfterLoadFailureRoutine());
    }

    private IEnumerator ReturnAfterLoadFailureRoutine()
    {
        yield return null;
        NavigateToLab("load_failed");
    }

    private void NavigateToLab(string playReturnStatus)
    {
        bool returnInsideExistingUnity =
            CoCreationPlayContext.UsesExistingUnityInstance;

        if (returnInsideExistingUnity)
        {
            CoCreationPlayContext.MarkEmbeddedReturnPending();
            CoCreationPlayContext.Clear();

#if UNITY_WEBGL && !UNITY_EDITOR
            SokobanReturnToCoCreationLab(playReturnStatus ?? "");
#endif

            const string entrySceneName = "CoCreation_Entry";
            if (!Application.CanStreamedLevelBeLoaded(entrySceneName))
            {
                Debug.LogError(
                    "CoCreationStagePlayController: CoCreation_Entry is unavailable."
                );
                return;
            }

            SceneManager.LoadScene(entrySceneName);
            return;
        }

        string returnUrl = ResolveReturnUrl(playReturnStatus);
        CoCreationPlayContext.Clear();

        if (string.IsNullOrWhiteSpace(returnUrl))
        {
            Debug.LogError(
                "CoCreationStagePlayController: No safe co-creation return URL is available."
            );
            return;
        }

#if UNITY_WEBGL && !UNITY_EDITOR
        SokobanNavigateCurrentPage(returnUrl);
#else
        Application.OpenURL(returnUrl);
#endif
    }

    private IEnumerator SendMetrics(string action)
    {
        yield return SendMetrics(
            action,
            requestTimeoutSeconds,
            "",
            null
        );
    }

    private IEnumerator SendMetrics(
        string action,
        int timeoutSeconds,
        string expectedStatus,
        Action<bool> onComplete)
    {
        if (string.IsNullOrWhiteSpace(CoCreationPlayContext.AttemptId)
            || string.IsNullOrWhiteSpace(CoCreationPlayContext.AttemptToken))
        {
            onComplete?.Invoke(false);
            yield break;
        }

        PlayMetricsRequest payload = new PlayMetricsRequest
        {
            attemptToken = CoCreationPlayContext.AttemptToken,
            durationSeconds = completed ? completedDuration : GetActiveDuration(),
            moveCount = moveCount,
            pushCount = pushCount,
            restartCount = restartCount,
            minimumMoves = minimumMoves,
            minimumPushes = minimumPushes
        };
        string endpoint = backendBaseUrl.TrimEnd('/')
            + "/api/play-attempts/"
            + UnityWebRequest.EscapeURL(CoCreationPlayContext.AttemptId)
            + "/"
            + action;

        using (UnityWebRequest request = UnityJsonWebRequest.CreatePost(
            endpoint,
            JsonUtility.ToJson(payload),
            timeoutSeconds))
        {
            yield return request.SendWebRequest();

            bool succeeded = request.result == UnityWebRequest.Result.Success;

            if (succeeded && !string.IsNullOrWhiteSpace(expectedStatus))
            {
                try
                {
                    PlayMetricsResponse response =
                        JsonUtility.FromJson<PlayMetricsResponse>(
                            request.downloadHandler.text
                        );
                    succeeded = response != null
                        && string.Equals(
                            response.status,
                            expectedStatus,
                            StringComparison.Ordinal
                        );
                }
                catch (Exception exception)
                {
                    succeeded = false;
                    Debug.LogWarning(
                        "CoCreationStagePlayController: Invalid "
                        + action
                        + " response: "
                        + exception.Message
                    );
                }
            }

            if (!succeeded)
            {
                Debug.LogWarning(
                    "CoCreationStagePlayController: Could not submit "
                    + action
                    + " metrics: "
                    + request.error
                    + " response="
                    + request.downloadHandler.text
                );
            }

            onComplete?.Invoke(succeeded);
        }
    }

    private void ResolveReferences()
    {
        levelData = levelData != null ? levelData : FindObjectOfType<LevelData>();
        levelLoader = levelLoader != null ? levelLoader : FindObjectOfType<LevelLoader>();
        levelManager = levelManager != null ? levelManager : FindObjectOfType<LevelManager>();
        levelSolver = levelSolver != null ? levelSolver : FindObjectOfType<LevelSolver>();
    }

    private float GetActiveDuration()
    {
        return firstMoveRecorded
            ? Mathf.Max(0f, Time.realtimeSinceStartup - firstMoveAt)
            : 0f;
    }

    private string ResolveReturnUrl(string playReturnStatus)
    {
        string candidate = CoCreationPlayContext.ReturnUrl;

        if (!TryGetSafeHttpUri(candidate, out Uri returnUri))
        {
            candidate = BuildFallbackReturnUrl();

            if (!TryGetSafeHttpUri(candidate, out returnUri))
            {
                return "";
            }
        }

        if (string.IsNullOrWhiteSpace(playReturnStatus))
        {
            return returnUri.AbsoluteUri;
        }

        UriBuilder builder = new UriBuilder(returnUri);
        string fragment = builder.Fragment.TrimStart('#');
        builder.Fragment = string.IsNullOrWhiteSpace(fragment)
            ? "playReturn=" + Uri.EscapeDataString(playReturnStatus)
            : fragment
                + "&playReturn="
                + Uri.EscapeDataString(playReturnStatus);
        return builder.Uri.AbsoluteUri;
    }

    private string BuildFallbackReturnUrl()
    {
        if (!TryGetSafeHttpUri(backendBaseUrl, out Uri baseUri))
        {
            return "";
        }

        UriBuilder builder = new UriBuilder(baseUri);
        builder.Path = builder.Path.TrimEnd('/') + "/";
        builder.Query = "";

        if (!string.IsNullOrWhiteSpace(CoCreationPlayContext.SessionId))
        {
            string fragment = "session="
                + Uri.EscapeDataString(CoCreationPlayContext.SessionId);

            if (!string.IsNullOrWhiteSpace(CoCreationPlayContext.VersionId))
            {
                fragment += "&stage="
                    + Uri.EscapeDataString(CoCreationPlayContext.VersionId);
            }

            builder.Fragment = fragment;
        }

        return builder.Uri.AbsoluteUri;
    }

    private static bool TryGetSafeHttpUri(string value, out Uri uri)
    {
        return PublicEndpointResolver.TryGetSafeHttpUri(value, out uri);
    }

    private static bool TryValidateRows(string[] rows, out string error)
    {
        return LevelMapUtilities.TryValidatePlayableRows(rows, "Stage", out error);
    }

    private static string[] CloneRows(string[] rows)
    {
        return LevelMapUtilities.CloneRows(rows) ?? new string[0];
    }
}

[Serializable]
public sealed class PlayMetricsRequest
{
    public string attemptToken;
    public float durationSeconds;
    public int moveCount;
    public int pushCount;
    public int restartCount;
    public int minimumMoves;
    public int minimumPushes;
}

[Serializable]
public sealed class PlayMetricsResponse
{
    public string attemptId;
    public string status;
}
