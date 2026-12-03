using System;
using System.Collections;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.SceneManagement;

#if UNITY_WEBGL && !UNITY_EDITOR
using System.Runtime.InteropServices;
#endif

[Serializable]
public sealed class OnlineMatchRecoverySnapshot
{
    public int version = 1;
    public string phase = "";
    public string matchId = "";
    public string roomCode = "";
    public string playerToken = "";
    public int playerNumber;
    public string studySessionId = "";
    public bool officialRoundFlow;
    public string sessionId = "";
    public string integrationToken = "";
    public string initialDraftMethod = "";
    public string[] draftRows;
    public string levelDesignPlanJson = "";
    public bool labWasOpen;
    public string[] pendingChallengeRows;
    public string pendingAiAssistantMode = "";
}

public static class OnlineMatchRecovery
{
    public const string PhaseCoCreation = "cocreation";
    public const string PhaseChallengeWaiting = "challenge_waiting";

    private const int RequestTimeoutSeconds = 10;
    private static string editorSnapshotJson = "";

#if UNITY_WEBGL && !UNITY_EDITOR
    [DllImport("__Internal")]
    private static extern void SokobanSaveOnlineMatchRecovery(string snapshotJson);

    [DllImport("__Internal")]
    private static extern string SokobanLoadOnlineMatchRecovery();

    [DllImport("__Internal")]
    private static extern void SokobanClearOnlineMatchRecovery();
#endif

    public static void SaveCoCreationState(bool labWasOpen)
    {
        if (!OnlineMatchContext.HasMatch || !CoCreationDraftContext.HasSession)
        {
            return;
        }

        LevelDesignPlan savedPlan = CoCreationDraftContext.GetSavedLevelDesignPlan();
        OnlineMatchRecoverySnapshot snapshot = new OnlineMatchRecoverySnapshot
        {
            version = 1,
            phase = PhaseCoCreation,
            matchId = OnlineMatchContext.MatchId,
            roomCode = OnlineMatchContext.RoomCode ?? "",
            playerToken = OnlineMatchContext.PlayerToken,
            playerNumber = OnlineMatchContext.PlayerNumber,
            studySessionId = CreativeWorkshopContext.GetOrCreateStudySessionId(),
            officialRoundFlow = LevelStudyRecorder.IsOfficialRoundFlow,
            sessionId = CoCreationDraftContext.SessionId,
            integrationToken = CoCreationDraftContext.IntegrationToken,
            initialDraftMethod = CoCreationDraftContext.InitialDraftMethod ?? "",
            draftRows = LevelMapUtilities.CloneRows(CoCreationDraftContext.Rows),
            levelDesignPlanJson = savedPlan != null ? JsonUtility.ToJson(savedPlan) : "",
            labWasOpen = labWasOpen,
            pendingChallengeRows = null,
            pendingAiAssistantMode = "",
        };

        WriteSnapshot(JsonUtility.ToJson(snapshot));
    }

    public static void SaveChallengeWaitingState()
    {
        if (!OnlineMatchContext.HasMatch)
        {
            return;
        }

        OnlineMatchRecoverySnapshot snapshot = new OnlineMatchRecoverySnapshot
        {
            version = 1,
            phase = PhaseChallengeWaiting,
            matchId = OnlineMatchContext.MatchId,
            roomCode = OnlineMatchContext.RoomCode ?? "",
            playerToken = OnlineMatchContext.PlayerToken,
            playerNumber = OnlineMatchContext.PlayerNumber,
            studySessionId = CreativeWorkshopContext.GetOrCreateStudySessionId(),
            officialRoundFlow = LevelStudyRecorder.IsOfficialRoundFlow,
            sessionId = "",
            integrationToken = "",
            initialDraftMethod = "",
            draftRows = null,
            levelDesignPlanJson = "",
            labWasOpen = false,
            pendingChallengeRows = OnlineMatchContext.HasPendingChallenge
                ? LevelMapUtilities.CloneRows(OnlineMatchContext.PendingChallengeRows)
                : null,
            pendingAiAssistantMode = OnlineMatchContext.PendingAiAssistantMode ?? "",
        };

        WriteSnapshot(JsonUtility.ToJson(snapshot));
    }

    public static void Clear()
    {
        editorSnapshotJson = "";
#if UNITY_WEBGL && !UNITY_EDITOR
        SokobanClearOnlineMatchRecovery();
#endif
    }

    public static bool TryLoadSnapshot(out OnlineMatchRecoverySnapshot snapshot)
    {
        snapshot = null;
        string raw = ReadSnapshot();
        if (string.IsNullOrWhiteSpace(raw))
        {
            return false;
        }

        try
        {
            snapshot = JsonUtility.FromJson<OnlineMatchRecoverySnapshot>(raw);
        }
        catch (Exception exception)
        {
            Debug.LogWarning("OnlineMatchRecovery: Invalid recovery snapshot JSON. " + exception.Message);
            Clear();
            snapshot = null;
            return false;
        }

        if (snapshot == null
            || snapshot.version != 1
            || string.IsNullOrWhiteSpace(snapshot.matchId)
            || string.IsNullOrWhiteSpace(snapshot.playerToken)
            || (snapshot.playerNumber != 1 && snapshot.playerNumber != 2)
            || (snapshot.phase != PhaseCoCreation && snapshot.phase != PhaseChallengeWaiting))
        {
            Clear();
            snapshot = null;
            return false;
        }

        return true;
    }

    public static bool HasStandalonePlayQuery()
    {
        string url = Application.absoluteURL;
        if (string.IsNullOrWhiteSpace(url))
        {
            return false;
        }

        return url.IndexOf("cocreationAttempt=", StringComparison.Ordinal) >= 0
            && url.IndexOf("cocreationPlay=", StringComparison.Ordinal) >= 0;
    }

    public static IEnumerator TryRecoverFromMenu(MonoBehaviour host, Func<bool> isCancelled)
    {
        if (host == null
            || OnlineMatchContext.HasMatch
            || HasStandalonePlayQuery()
            || !TryLoadSnapshot(out OnlineMatchRecoverySnapshot snap))
        {
            yield break;
        }

        string backendBaseUrl = PublicEndpointResolver.ResolveBackendBaseUrl(
            OnlineMatchClient.DefaultBackendBaseUrl
        );
        string roomEndpoint = backendBaseUrl.TrimEnd('/')
            + "/online/rooms/"
            + Uri.EscapeDataString(snap.matchId);

        OnlineRoomState roomState = null;
        using (UnityWebRequest roomRequest = UnityWebRequest.Get(roomEndpoint))
        {
            roomRequest.SetRequestHeader("X-Player-Token", snap.playerToken);
            roomRequest.timeout = RequestTimeoutSeconds;
            yield return roomRequest.SendWebRequest();

            if (isCancelled != null && isCancelled())
            {
                yield break;
            }

            if (roomRequest.result != UnityWebRequest.Result.Success)
            {
                if (OnlineMatchClient.IsTerminalClientError(roomRequest.responseCode))
                {
                    Clear();
                }
                else
                {
                    Debug.LogWarning(
                        "OnlineMatchRecovery: Room check skipped due to transient error: "
                        + roomRequest.error
                    );
                }
                yield break;
            }

            try
            {
                roomState = JsonUtility.FromJson<OnlineRoomState>(
                    roomRequest.downloadHandler.text
                );
            }
            catch (Exception exception)
            {
                Debug.LogWarning("OnlineMatchRecovery: Invalid room JSON: " + exception.Message);
                Clear();
                yield break;
            }
        }

        OnlinePlayerState ownPlayer = roomState != null
            ? roomState.FindPlayer(snap.playerNumber)
            : null;
        if (roomState == null
            || string.IsNullOrWhiteSpace(roomState.matchId)
            || ownPlayer == null
            || roomState.status == "cancelled"
            || roomState.status == "results_ready"
            || ownPlayer.resultSubmitted)
        {
            Clear();
            yield break;
        }

        RestoreStudySessionFlags(snap);

        if (ownPlayer.challengeSubmitted)
        {
            if (!Application.CanStreamedLevelBeLoaded("Challenge_Waiting"))
            {
                yield break;
            }
            OnlineMatchContext.Restore(
                snap.matchId,
                snap.roomCode,
                snap.playerToken,
                snap.playerNumber,
                roomState
            );
            SaveChallengeWaitingState();
            SceneManager.LoadScene("Challenge_Waiting");
            yield break;
        }

        if (snap.phase == PhaseChallengeWaiting)
        {
            if (snap.pendingChallengeRows != null
                && snap.pendingChallengeRows.Length == 10
                && Application.CanStreamedLevelBeLoaded("Challenge_Waiting"))
            {
                OnlineMatchContext.Restore(
                    snap.matchId,
                    snap.roomCode,
                    snap.playerToken,
                    snap.playerNumber,
                    roomState
                );
                OnlineMatchContext.StageChallenge(
                    snap.pendingChallengeRows,
                    snap.pendingAiAssistantMode
                );
                SaveChallengeWaitingState();
                SceneManager.LoadScene("Challenge_Waiting");
            }
            else
            {
                Clear();
            }
            yield break;
        }

        if (snap.phase == PhaseCoCreation && roomState.status == "waiting_for_challenges")
        {
            if (string.IsNullOrWhiteSpace(snap.sessionId)
                || string.IsNullOrWhiteSpace(snap.integrationToken)
                || snap.draftRows == null
                || snap.draftRows.Length != 10)
            {
                Clear();
                yield break;
            }

            string coCreationBaseUrl = PublicEndpointResolver.ResolveCoCreationBaseUrl(
                PublicEndpointResolver.ProductionOrigin + "/cocreation"
            );
            string sessionEndpoint = coCreationBaseUrl.TrimEnd('/')
                + "/api/integrations/sessions/"
                + UnityWebRequest.EscapeURL(snap.sessionId);

            CoCreationIntegrationResponse integration = null;
            using (UnityWebRequest sessionRequest = UnityWebRequest.Get(sessionEndpoint))
            {
                sessionRequest.SetRequestHeader(
                    "Authorization",
                    "Bearer " + snap.integrationToken
                );
                sessionRequest.timeout = RequestTimeoutSeconds;
                yield return sessionRequest.SendWebRequest();

                if (isCancelled != null && isCancelled())
                {
                    yield break;
                }

                if (sessionRequest.result != UnityWebRequest.Result.Success)
                {
                    if (OnlineMatchClient.IsTerminalClientError(sessionRequest.responseCode))
                    {
                        Clear();
                    }
                    else
                    {
                        Debug.LogWarning(
                            "OnlineMatchRecovery: Co-creation session check skipped due to transient error: "
                            + sessionRequest.error
                        );
                    }
                    yield break;
                }

                try
                {
                    integration = JsonUtility.FromJson<CoCreationIntegrationResponse>(
                        sessionRequest.downloadHandler.text
                    );
                }
                catch (Exception exception)
                {
                    Debug.LogWarning(
                        "OnlineMatchRecovery: Invalid co-creation session JSON: " + exception.Message
                    );
                    Clear();
                    yield break;
                }
            }

            if (integration != null
                && integration.status == "completed"
                && integration.finalRows != null
                && integration.finalRows.Length == 10
                && !string.IsNullOrWhiteSpace(integration.designerIntention))
            {
                if (!Application.CanStreamedLevelBeLoaded("Challenge_Waiting"))
                {
                    yield break;
                }
                OnlineMatchContext.Restore(
                    snap.matchId,
                    snap.roomCode,
                    snap.playerToken,
                    snap.playerNumber,
                    roomState
                );
                OnlineMatchContext.StageChallenge(
                    integration.finalRows,
                    snap.initialDraftMethod
                );
                SaveChallengeWaitingState();
                SceneManager.LoadScene("Challenge_Waiting");
                yield break;
            }

            if (!Application.CanStreamedLevelBeLoaded("CoCreation_Entry"))
            {
                yield break;
            }

            LevelDesignPlan plan = null;
            if (!string.IsNullOrWhiteSpace(snap.levelDesignPlanJson))
            {
                try
                {
                    plan = JsonUtility.FromJson<LevelDesignPlan>(snap.levelDesignPlanJson);
                }
                catch (Exception exception)
                {
                    Debug.LogWarning(
                        "OnlineMatchRecovery: Could not restore LevelDesignPlan: " + exception.Message
                    );
                }
            }

            OnlineMatchContext.Restore(
                snap.matchId,
                snap.roomCode,
                snap.playerToken,
                snap.playerNumber,
                roomState
            );
            CoCreationDraftContext.RestoreSession(
                snap.draftRows,
                snap.initialDraftMethod,
                snap.sessionId,
                snap.integrationToken,
                plan,
                autoOpenLab: snap.labWasOpen
            );
            SceneManager.LoadScene("CoCreation_Entry");
            yield break;
        }

        Clear();
    }

    private static void RestoreStudySessionFlags(OnlineMatchRecoverySnapshot snap)
    {
        if (!string.IsNullOrWhiteSpace(snap.studySessionId))
        {
            PlayerPrefs.SetString(
                CreativeWorkshopContext.StudySessionIdPrefsKey,
                snap.studySessionId
            );
            PlayerPrefs.Save();
        }

        if (snap.officialRoundFlow)
        {
            LevelStudyRecorder.MarkMenuStartedFlow();
        }
    }

    private static void WriteSnapshot(string json)
    {
        editorSnapshotJson = json ?? "";
#if UNITY_WEBGL && !UNITY_EDITOR
        SokobanSaveOnlineMatchRecovery(editorSnapshotJson);
#endif
    }

    private static string ReadSnapshot()
    {
#if UNITY_WEBGL && !UNITY_EDITOR
        return SokobanLoadOnlineMatchRecovery() ?? "";
#else
        return editorSnapshotJson ?? "";
#endif
    }
}
