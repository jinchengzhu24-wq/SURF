using System;
using System.Collections;
using System.Collections.Generic;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

public class QuestionnaireController : MonoBehaviour
{
    private const string DefaultBackendBaseUrl = PublicEndpointResolver.ProductionOrigin;
    private const string SurveyResponsePath = "/record-survey-response";
    private const string SurveySubmissionStatusPath = "/survey-submission-status";
    private const string PlayerNamePrefsKey = "SokobanSurveyPlayerName";
    private const string PreSurveyVerifiedSessionPrefsKey = "SokobanPreSurveyVerifiedSessionId";
    private const int RequiredAnswerCount = 3;
    private const string OnlinePreMatchSurveyId = "online_pre_match_survey";
    private const string OnlinePostMatchSurveyId = "online_post_match_survey";
    private const float ExternalPollIntervalSeconds = 3f;

    [Header("Survey")]
    public string surveyId = "post_play_survey";
    public string surveyTitle = "Questionnaire";
    public string nextSceneName = "";

    [Header("Scene UI")]
    public Button submitButton;
    public InputField playerNameInput;

    [Header("External Questionnaire")]
    [Tooltip("When set, this scene opens the survey in the browser and uses Submit as Leave.")]
    public string externalSurveyUrl = "";
    public Button externalSurveyLinkButton;
    public Button checkSubmissionButton;
    public Text externalStatusText;
    [Tooltip("Optional first-survey-only Skip button shown once prior submission is verified.")]
    public Button alwaysAvailableContinueButton;
    public GameObject skipSectionRoot;

    [Header("Pre-Survey Code Fallback")]
    public Button verifyByCodeToggleButton;
    public GameObject verifyByCodePanel;
    public InputField participantCodeInput;
    public Button verifyByCodeSubmitButton;
    public Button verifyByCodeCloseButton;
    public Text verifyByCodeStatusText;

    [Header("Player Name Input")]
    public bool requirePlayerName = true;
    public bool startsSurveyPair;
    public Font pixelFont;
    public string playerNamePlaceholder = "Enter your nickname";
    [Min(0)]
    public int playerNameCharacterLimit = 24;

    [Header("Backend")]
    public string backendBaseUrl = DefaultBackendBaseUrl;
    public int requestTimeoutSeconds = 5;
    public bool logSurveyEvents = true;

    private readonly Dictionary<int, QuestionnaireOptionButton> selectedOptions =
        new Dictionary<int, QuestionnaireOptionButton>();
    private QuestionnaireOptionButton[] optionButtons = new QuestionnaireOptionButton[0];
    private QuestionnaireScoreSlider[] scoreSliders = new QuestionnaireScoreSlider[0];
    private float startedAt;
    private bool isSubmitting;
    private bool externalSurveyOpened;
    private bool externalSurveyVerified;
    private bool isCheckingExternalStatus;
    private bool isCheckingSkipStatus;
    private bool isVerifyingByCode;
    private bool shouldCheckCurrentOnFocus;
    private Coroutine externalPollCoroutine;

    private void Awake()
    {
        if (startsSurveyPair)
        {
            BeginSurveyPair();
        }

        startedAt = Time.realtimeSinceStartup;
    }

    private void Start()
    {
        ResolveSceneReferences();
        ConfigurePlayerNameInput();
        ConfigureParticipantCodeInput();
        InitializeExternalSurveyState();
        WireButtons();
        UpdateSubmitState();
        TriggerInitialVerificationChecks();
    }

    private void OnApplicationFocus(bool hasFocus)
    {
        if (hasFocus
            && UsesExternalSurvey
            && !externalSurveyVerified
            && shouldCheckCurrentOnFocus)
        {
            CheckExternalSurveySubmissionNow();
        }
    }

    private void OnDestroy()
    {
        if (playerNameInput != null)
        {
            playerNameInput.onValueChanged.RemoveListener(OnPlayerNameChanged);
        }

        StopExternalPolling();
    }

    private void ResolveSceneReferences()
    {
        optionButtons = FindObjectsOfType<QuestionnaireOptionButton>();
        scoreSliders = FindObjectsOfType<QuestionnaireScoreSlider>();

        if (submitButton == null)
        {
            GameObject submitObject = GameObject.Find("SubmitButton");

            if (submitObject != null)
            {
                submitButton = submitObject.GetComponent<Button>();
            }
        }

        if (playerNameInput == null)
        {
            GameObject inputObject = GameObject.Find("InputField");

            if (inputObject != null)
            {
                playerNameInput = inputObject.GetComponent<InputField>();
            }
        }

        if (playerNameInput == null)
        {
            playerNameInput = FindObjectOfType<InputField>();
        }
    }

    private void WireButtons()
    {
        for (int i = 0; i < scoreSliders.Length; i++)
        {
            scoreSliders[i].Prepare();
        }

        for (int i = 0; i < optionButtons.Length; i++)
        {
            QuestionnaireOptionButton option = optionButtons[i];
            option.ResolveReferences();
            option.Button.onClick.RemoveAllListeners();
            option.Button.onClick.AddListener(() => SelectOption(option));
        }

        RefreshSelectionVisuals();

        if (submitButton != null)
        {
            submitButton.onClick.RemoveAllListeners();
            submitButton.onClick.AddListener(
                UsesExternalSurvey ? (UnityEngine.Events.UnityAction)Leave : Submit
            );
        }

        if (externalSurveyLinkButton != null)
        {
            externalSurveyLinkButton.onClick.RemoveAllListeners();
            externalSurveyLinkButton.onClick.AddListener(OpenExternalSurvey);
            externalSurveyLinkButton.interactable = !isSubmitting;
        }

        if (checkSubmissionButton != null)
        {
            checkSubmissionButton.onClick.RemoveAllListeners();
            checkSubmissionButton.onClick.AddListener(CheckExternalSurveySubmissionNow);
        }

        if (alwaysAvailableContinueButton != null)
        {
            alwaysAvailableContinueButton.onClick.RemoveAllListeners();
            alwaysAvailableContinueButton.onClick.AddListener(ContinueWithoutExternalSurvey);
            alwaysAvailableContinueButton.interactable = true;
        }

        if (verifyByCodeToggleButton != null)
        {
            verifyByCodeToggleButton.onClick.RemoveAllListeners();
            verifyByCodeToggleButton.onClick.AddListener(ToggleVerifyByCodePanel);
        }

        if (verifyByCodeSubmitButton != null)
        {
            verifyByCodeSubmitButton.onClick.RemoveAllListeners();
            verifyByCodeSubmitButton.onClick.AddListener(VerifyByCode);
        }

        if (verifyByCodeCloseButton != null)
        {
            verifyByCodeCloseButton.onClick.RemoveAllListeners();
            verifyByCodeCloseButton.onClick.AddListener(ToggleVerifyByCodePanel);
        }

        if (playerNameInput != null)
        {
            playerNameInput.onValueChanged.RemoveListener(OnPlayerNameChanged);
            playerNameInput.onValueChanged.AddListener(OnPlayerNameChanged);
        }
    }

    private void ConfigureParticipantCodeInput()
    {
        if (participantCodeInput == null)
        {
            return;
        }

        participantCodeInput.contentType = InputField.ContentType.Standard;
        participantCodeInput.lineType = InputField.LineType.SingleLine;
        participantCodeInput.characterLimit = 24;
        participantCodeInput.caretWidth = 2;
        participantCodeInput.customCaretColor = true;
        participantCodeInput.caretColor = new Color(0.08f, 0.12f, 0.18f, 1f);
        participantCodeInput.selectionColor = new Color(0.24f, 0.48f, 0.9f, 0.35f);

        if (participantCodeInput.textComponent != null)
        {
            ApplyInputTextStyle(
                participantCodeInput.textComponent,
                Color.black,
                FontStyle.Normal
            );
        }

        Text placeholderText = participantCodeInput.placeholder as Text;

        if (placeholderText != null)
        {
            if (IsBlank(placeholderText.text))
            {
                placeholderText.text = "Participant code";
            }

            ApplyInputTextStyle(
                placeholderText,
                new Color(0f, 0f, 0f, 0.45f),
                FontStyle.Normal
            );
        }

        Image background = participantCodeInput.GetComponent<Image>();

        if (background != null)
        {
            background.color = new Color(0.96f, 0.98f, 1f, 1f);
        }

        participantCodeInput.ForceLabelUpdate();
    }

    private void InitializeExternalSurveyState()
    {
        externalSurveyVerified = false;
        isCheckingExternalStatus = false;
        isCheckingSkipStatus = false;
        isVerifyingByCode = false;
        shouldCheckCurrentOnFocus = false;

        if (UsesExternalSurvey)
        {
            SetSkipSectionVisible(false);

            if (verifyByCodePanel != null)
            {
                verifyByCodePanel.SetActive(false);
            }

            SetExternalStatusText(
                "Click OPEN QUESTIONNAIRE and submit the survey to unlock "
                + GetSubmitButtonVerb()
                + "."
            );
            SetVerifyByCodeStatusText("");
        }
    }

    private void TriggerInitialVerificationChecks()
    {
        if (!UsesExternalSurvey)
        {
            return;
        }

        if (IsOnlinePreMatchSurvey)
        {
            string storedSessionId = PlayerPrefs.GetString(
                PreSurveyVerifiedSessionPrefsKey,
                ""
            ).Trim();

            if (!IsBlank(storedSessionId))
            {
                StartCoroutine(CheckPriorPreSurveyForSkipRoutine(storedSessionId));
            }
        }
        else if (IsOnlinePostMatchSurvey
            && !IsBlank(OnlineMatchContext.PendingSurveyMatchId)
            && !externalSurveyVerified
            && !isCheckingExternalStatus)
        {
            // Silent entry check (e.g. already submitted before a refresh): only a verified
            // submission changes the status text, so a player who has not opened the survey
            // yet never sees "Not submitted yet" on arrival.
            StartCoroutine(CheckExternalSurveyRoutine(showCheckingStatus: false));
        }
    }

    private void ConfigurePlayerNameInput()
    {
        if (playerNameInput == null)
        {
            return;
        }

        playerNameInput.contentType = InputField.ContentType.Standard;
        playerNameInput.lineType = InputField.LineType.SingleLine;
        playerNameInput.characterLimit = Mathf.Max(0, playerNameCharacterLimit);
        playerNameInput.caretWidth = 2;
        playerNameInput.customCaretColor = true;
        playerNameInput.caretColor = new Color(0.08f, 0.12f, 0.18f, 1f);
        playerNameInput.selectionColor = new Color(0.24f, 0.48f, 0.9f, 0.35f);

        if (playerNameInput.textComponent != null)
        {
            ApplyInputTextStyle(
                playerNameInput.textComponent,
                Color.black,
                FontStyle.Normal
            );
        }

        Text placeholderText = playerNameInput.placeholder as Text;

        if (placeholderText != null)
        {
            placeholderText.text = IsBlank(playerNamePlaceholder)
                ? "Enter your nickname"
                : playerNamePlaceholder;
            ApplyInputTextStyle(
                placeholderText,
                new Color(0f, 0f, 0f, 0.45f),
                FontStyle.Normal
            );
        }

        Image background = playerNameInput.GetComponent<Image>();

        if (background != null)
        {
            background.color = new Color(0.96f, 0.98f, 1f, 1f);
        }

        playerNameInput.ForceLabelUpdate();
    }

    private void ApplyInputTextStyle(Text text, Color color, FontStyle fontStyle)
    {
        if (pixelFont != null)
        {
            text.font = pixelFont;
        }

        text.color = color;
        text.fontStyle = fontStyle;
        text.alignment = TextAnchor.MiddleLeft;
        text.horizontalOverflow = HorizontalWrapMode.Wrap;
        text.verticalOverflow = VerticalWrapMode.Truncate;
        text.supportRichText = false;
    }

    private void SelectOption(QuestionnaireOptionButton selectedOption)
    {
        selectedOptions[selectedOption.questionIndex] = selectedOption;
        RefreshSelectionVisuals();
        UpdateSubmitState();
    }

    private void RefreshSelectionVisuals()
    {
        for (int i = 0; i < optionButtons.Length; i++)
        {
            QuestionnaireOptionButton option = optionButtons[i];
            QuestionnaireOptionButton selectedOption;
            bool selected = selectedOptions.TryGetValue(option.questionIndex, out selectedOption)
                && selectedOption.optionIndex == option.optionIndex;
            option.SetSelected(selected);
        }
    }

    private bool IsOnlinePreMatchSurvey
    {
        get
        {
            return string.Equals(
                surveyId,
                OnlinePreMatchSurveyId,
                StringComparison.Ordinal
            );
        }
    }

    private bool IsOnlinePostMatchSurvey
    {
        get
        {
            return string.Equals(
                surveyId,
                OnlinePostMatchSurveyId,
                StringComparison.Ordinal
            );
        }
    }

    private bool canSkipPreSurvey;

    private void UpdateSubmitState()
    {
        if (submitButton != null)
        {
            submitButton.interactable = UsesExternalSurvey
                ? externalSurveyVerified && !isSubmitting
                : !isSubmitting && IsComplete();
        }

        if (externalSurveyLinkButton != null)
        {
            externalSurveyLinkButton.interactable = !isSubmitting;
        }

        if (checkSubmissionButton != null)
        {
            checkSubmissionButton.interactable = UsesExternalSurvey
                && !isSubmitting
                && !isCheckingExternalStatus;
        }

        if (verifyByCodeSubmitButton != null)
        {
            verifyByCodeSubmitButton.interactable = !isSubmitting && !isVerifyingByCode;
        }

        if (alwaysAvailableContinueButton != null)
        {
            alwaysAvailableContinueButton.interactable = !isSubmitting && canSkipPreSurvey;
        }
    }

    public void OpenExternalSurvey()
    {
        string surveyUrl = BuildExternalSurveyLaunchUrl(
            externalSurveyUrl,
            backendBaseUrl,
            surveyId,
            GetOrCreateSessionId(),
            OnlineMatchContext.PendingSurveyMatchId,
            OnlineMatchContext.PendingSurveyRoomCode,
            OnlineMatchContext.PendingSurveyPlayerNumber
        );

        if (IsBlank(surveyUrl))
        {
            Debug.LogError(
                "QuestionnaireController: External survey URL must be an HTTP/HTTPS URL or a root-relative path."
            );
            SetExternalStatusText("Invalid external survey URL.");
            return;
        }

        Application.OpenURL(surveyUrl);
        externalSurveyOpened = true;
        shouldCheckCurrentOnFocus = true;
        SetExternalStatusText(
            "Survey opened. Submit it in the browser, then return here..."
        );
        StartExternalPolling();
        UpdateSubmitState();
    }

    public void CheckExternalSurveySubmissionNow()
    {
        if (!UsesExternalSurvey || isSubmitting || isCheckingExternalStatus)
        {
            return;
        }

        if (externalSurveyVerified)
        {
            UpdateSubmitState();
            return;
        }

        shouldCheckCurrentOnFocus = true;
        StartCoroutine(CheckExternalSurveyRoutine(showCheckingStatus: true));
    }

    public void Leave()
    {
        if (!UsesExternalSurvey || !externalSurveyVerified || isSubmitting)
        {
            return;
        }

        OnlineMatchContext.ClearPendingPostMatchSurvey();
        SceneManager.LoadScene(IsBlank(nextSceneName) ? "Menu" : nextSceneName);
    }

    // Bound in Questionnaire(Online1). Visible only after backend verifies
    // a prior pre-match submission (Scheme C).
    public void ContinueWithoutExternalSurvey()
    {
        if (!UsesExternalSurvey || isSubmitting || !canSkipPreSurvey)
        {
            return;
        }

        OnlineMatchContext.ClearPendingPostMatchSurvey();
        SceneManager.LoadScene(IsBlank(nextSceneName) ? "Menu" : nextSceneName);
    }

    public void ToggleVerifyByCodePanel()
    {
        if (verifyByCodePanel == null)
        {
            return;
        }

        bool nextActive = !verifyByCodePanel.activeSelf;
        verifyByCodePanel.SetActive(nextActive);

        if (nextActive)
        {
            SetVerifyByCodeStatusText("");
        }
    }

    public void VerifyByCode()
    {
        if (isSubmitting || isVerifyingByCode)
        {
            return;
        }

        string participantCode = participantCodeInput != null
            ? participantCodeInput.text.Trim()
            : "";

        if (IsBlank(participantCode))
        {
            SetVerifyByCodeStatusText("Enter your participant code.");
            return;
        }

        StartCoroutine(VerifyByCodeRoutine(participantCode));
    }

    private void StartExternalPolling()
    {
        StopExternalPolling();

        if (!externalSurveyVerified)
        {
            externalPollCoroutine = StartCoroutine(PollExternalSurveySubmission());
        }
    }

    private void StopExternalPolling()
    {
        if (externalPollCoroutine != null)
        {
            StopCoroutine(externalPollCoroutine);
            externalPollCoroutine = null;
        }
    }

    private IEnumerator PollExternalSurveySubmission()
    {
        while (UsesExternalSurvey && !externalSurveyVerified)
        {
            yield return new WaitForSecondsRealtime(ExternalPollIntervalSeconds);

            if (!UsesExternalSurvey || externalSurveyVerified)
            {
                yield break;
            }

            if (!isCheckingExternalStatus)
            {
                yield return StartCoroutine(CheckExternalSurveyRoutine(showCheckingStatus: false));
            }
        }

        externalPollCoroutine = null;
    }

    private IEnumerator CheckExternalSurveyRoutine(bool showCheckingStatus)
    {
        if (isCheckingExternalStatus)
        {
            yield break;
        }

        isCheckingExternalStatus = true;
        UpdateSubmitState();

        if (showCheckingStatus)
        {
            SetExternalStatusText("Checking survey submission...");
        }

        string sessionId = GetOrCreateSessionId();
        string url = BuildSubmissionStatusUrl(
            surveyId,
            sessionId,
            IsOnlinePostMatchSurvey ? OnlineMatchContext.PendingSurveyMatchId : "",
            ""
        );

        UnityWebRequest.Result requestResult;
        long responseCode;
        string requestError;
        string responseText;

        using (UnityWebRequest request = UnityWebRequest.Get(url))
        {
            request.timeout = Mathf.Max(1, requestTimeoutSeconds);
            yield return request.SendWebRequest();
            requestResult = request.result;
            responseCode = request.responseCode;
            requestError = request.error;
            responseText = request.downloadHandler != null ? request.downloadHandler.text : "";
        }

        isCheckingExternalStatus = false;

        if (requestResult == UnityWebRequest.Result.Success
            && TryParseSubmissionStatus(responseText, out SurveySubmissionStatusResponse status))
        {
            if (status.submitted)
            {
                externalSurveyVerified = true;
                StopExternalPolling();

                if (IsOnlinePreMatchSurvey && !IsBlank(sessionId))
                {
                    PlayerPrefs.SetString(PreSurveyVerifiedSessionPrefsKey, sessionId);
                    PlayerPrefs.Save();
                }

                SetExternalStatusText(
                    "Submission verified! Click " + GetSubmitButtonVerb() + " to proceed."
                );
            }
            else if (showCheckingStatus || externalSurveyOpened)
            {
                SetExternalStatusText(
                    "Not submitted yet. Finish the survey in browser; unlocks automatically."
                );
            }
        }
        else
        {
            Debug.LogWarning(
                "Questionnaire submission status check failed:"
                + " url=" + url
                + ", error=" + requestError
                + ", responseCode=" + responseCode
            );

            if (showCheckingStatus)
            {
                SetExternalStatusText(
                    responseCode > 0
                        ? "Check failed (HTTP " + responseCode + "). Retrying automatically..."
                        : "Network error checking status. Retrying automatically..."
                );
            }
        }

        UpdateSubmitState();
    }

    private IEnumerator CheckPriorPreSurveyForSkipRoutine(string priorSessionId)
    {
        if (isCheckingSkipStatus || IsBlank(priorSessionId))
        {
            yield break;
        }

        isCheckingSkipStatus = true;
        string url = BuildSubmissionStatusUrl(
            OnlinePreMatchSurveyId,
            priorSessionId,
            "",
            ""
        );

        UnityWebRequest.Result requestResult;
        long responseCode;
        string requestError;
        string responseText;

        using (UnityWebRequest request = UnityWebRequest.Get(url))
        {
            request.timeout = Mathf.Max(1, requestTimeoutSeconds);
            yield return request.SendWebRequest();
            requestResult = request.result;
            responseCode = request.responseCode;
            requestError = request.error;
            responseText = request.downloadHandler != null ? request.downloadHandler.text : "";
        }

        isCheckingSkipStatus = false;

        if (requestResult == UnityWebRequest.Result.Success
            && TryParseSubmissionStatus(responseText, out SurveySubmissionStatusResponse status))
        {
            if (status.submitted)
            {
                SetSkipSectionVisible(true);
            }
            else
            {
                PlayerPrefs.DeleteKey(PreSurveyVerifiedSessionPrefsKey);
                PlayerPrefs.Save();
                SetSkipSectionVisible(false);
            }
        }
        else
        {
            Debug.LogWarning(
                "Prior pre-survey SKIP check failed:"
                + " url=" + url
                + ", error=" + requestError
                + ", responseCode=" + responseCode
            );
            SetSkipSectionVisible(false);
        }

        UpdateSubmitState();
    }

    private IEnumerator VerifyByCodeRoutine(string participantCode)
    {
        isVerifyingByCode = true;
        UpdateSubmitState();
        SetVerifyByCodeStatusText("Verifying participant code...");

        string url = BuildSubmissionStatusUrl(
            OnlinePreMatchSurveyId,
            "",
            "",
            participantCode
        );

        UnityWebRequest.Result requestResult;
        long responseCode;
        string requestError;
        string responseText;

        using (UnityWebRequest request = UnityWebRequest.Get(url))
        {
            request.timeout = Mathf.Max(1, requestTimeoutSeconds);
            yield return request.SendWebRequest();
            requestResult = request.result;
            responseCode = request.responseCode;
            requestError = request.error;
            responseText = request.downloadHandler != null ? request.downloadHandler.text : "";
        }

        isVerifyingByCode = false;

        if (requestResult == UnityWebRequest.Result.Success
            && TryParseSubmissionStatus(responseText, out SurveySubmissionStatusResponse status))
        {
            if (status.submitted)
            {
                externalSurveyVerified = true;
                StopExternalPolling();
                SetSkipSectionVisible(true);
                SetVerifyByCodeStatusText("Verified! Click SKIP or CONTINUE.");
                SetExternalStatusText(
                    "Verified by participant code! Click CONTINUE or SKIP."
                );
            }
            else
            {
                SetVerifyByCodeStatusText("No finished round 1 for that code (round 2 only).");
            }
        }
        else
        {
            Debug.LogWarning(
                "Participant code verification failed:"
                + " url=" + url
                + ", error=" + requestError
                + ", responseCode=" + responseCode
            );
            SetVerifyByCodeStatusText(
                responseCode > 0
                    ? "Verification failed (HTTP " + responseCode + ")."
                    : "Network error. Please try again."
            );
        }

        UpdateSubmitState();
    }

    private string BuildSubmissionStatusUrl(
        string targetSurveyId,
        string studySessionId,
        string matchId,
        string participantCode)
    {
        StringBuilder queryBuilder = new StringBuilder();
        AppendQueryParameter(
            queryBuilder,
            "surveyId",
            IsBlank(targetSurveyId) ? surveyId : targetSurveyId
        );
        AppendQueryParameter(queryBuilder, "studySessionId", studySessionId);
        AppendQueryParameter(queryBuilder, "matchId", matchId);
        AppendQueryParameter(queryBuilder, "participantCode", participantCode);

        string baseUrl = GetBackendUrl(SurveySubmissionStatusPath);
        return queryBuilder.Length > 0
            ? baseUrl + "?" + queryBuilder.ToString()
            : baseUrl;
    }

    private static bool TryParseSubmissionStatus(
        string responseText,
        out SurveySubmissionStatusResponse status)
    {
        status = null;

        if (IsBlank(responseText))
        {
            return false;
        }

        try
        {
            status = JsonUtility.FromJson<SurveySubmissionStatusResponse>(responseText);
            return status != null;
        }
        catch (Exception ex)
        {
            Debug.LogWarning("Failed to parse survey submission status JSON: " + ex.Message);
            return false;
        }
    }

    private void SetSkipSectionVisible(bool visible)
    {
        canSkipPreSurvey = visible;

        if (skipSectionRoot != null)
        {
            skipSectionRoot.SetActive(visible);
        }
        else if (alwaysAvailableContinueButton != null)
        {
            alwaysAvailableContinueButton.gameObject.SetActive(visible);
        }
    }

    private void SetExternalStatusText(string message)
    {
        if (externalStatusText != null)
        {
            externalStatusText.text = message ?? "";
        }
    }

    private void SetVerifyByCodeStatusText(string message)
    {
        if (verifyByCodeStatusText != null)
        {
            verifyByCodeStatusText.text = message ?? "";
        }
    }

    private string GetSubmitButtonVerb()
    {
        return IsOnlinePreMatchSurvey ? "CONTINUE" : "LEAVE";
    }

    private bool IsComplete()
    {
        if (scoreSliders.Length > 0)
        {
            HashSet<int> scoreQuestionIndexes = new HashSet<int>();

            for (int i = 0; i < scoreSliders.Length; i++)
            {
                QuestionnaireScoreSlider scoreSlider = scoreSliders[i];

                if (!scoreSlider.HasValidScore)
                {
                    return false;
                }

                scoreQuestionIndexes.Add(scoreSlider.questionIndex);
            }

            bool allScoresPresent = scoreSliders.Length == RequiredAnswerCount
                && scoreQuestionIndexes.Count == RequiredAnswerCount;
            return allScoresPresent
                && (!requirePlayerName || !IsBlank(PlayerNameValue));
        }

        HashSet<int> questionIndexes = new HashSet<int>();

        for (int i = 0; i < optionButtons.Length; i++)
        {
            questionIndexes.Add(optionButtons[i].questionIndex);
        }

        int selectedQuestionCount = 0;

        foreach (int questionIndex in questionIndexes)
        {
            if (selectedOptions.ContainsKey(questionIndex))
            {
                selectedQuestionCount++;
            }
        }

        bool allOptionsSelected = questionIndexes.Count == RequiredAnswerCount
            && selectedQuestionCount == RequiredAnswerCount;

        if (!allOptionsSelected)
        {
            return false;
        }

        return !requirePlayerName || !IsBlank(PlayerNameValue);
    }

    private void OnPlayerNameChanged(string value)
    {
        UpdateSubmitState();
    }

    private void Submit()
    {
        if (isSubmitting || !IsComplete())
        {
            return;
        }

        SavePlayerName();
        StartCoroutine(SubmitRoutine());
    }

    private IEnumerator SubmitRoutine()
    {
        isSubmitting = true;
        UpdateSubmitState();

        SurveyResponseRecord record = CreateResponseRecord();
        string json = JsonUtility.ToJson(record);
        string url = GetBackendUrl(SurveyResponsePath);
        UnityWebRequest.Result requestResult;
        long responseCode;
        string requestError;

        using (UnityWebRequest request = UnityJsonWebRequest.CreatePost(url, json, requestTimeoutSeconds))
        {
            yield return request.SendWebRequest();
            requestResult = request.result;
            responseCode = request.responseCode;
            requestError = request.error;
        }

        if (requestResult == UnityWebRequest.Result.Success)
        {
            if (!IsBlank(record.matchId))
            {
                OnlineMatchContext.ClearPendingPostMatchSurvey();
            }

            if (logSurveyEvents)
            {
                Debug.Log("Questionnaire submitted: responseId=" + record.responseId + ", surveyId=" + record.surveyId);
            }

            if (!IsBlank(nextSceneName))
            {
                yield return new WaitForSeconds(0.75f);
                SceneManager.LoadScene(nextSceneName);
            }
            UpdateSubmitState();
            yield break;
        }
        else
        {
            Debug.LogWarning(
                "Questionnaire submit failed:"
                + " url=" + url
                + ", error=" + requestError
                + ", responseCode=" + responseCode
            );
        }

        isSubmitting = false;
        UpdateSubmitState();
    }

    private SurveyResponseRecord CreateResponseRecord()
    {
        if (scoreSliders.Length > 0)
        {
            return CreateScoreResponseRecord();
        }

        List<int> questionIndexes = new List<int>(selectedOptions.Keys);
        questionIndexes.Sort();
        SurveyAnswerRecord[] answers = new SurveyAnswerRecord[questionIndexes.Count];

        for (int i = 0; i < questionIndexes.Count; i++)
        {
            QuestionnaireOptionButton option = selectedOptions[questionIndexes[i]];
            option.ResolveReferences();
            answers[i] = new SurveyAnswerRecord
            {
                questionIndex = option.questionIndex,
                questionId = option.questionId,
                questionText = option.QuestionTextValue,
                optionIndex = option.optionIndex,
                optionId = option.optionId,
                optionText = option.OptionTextValue
            };
        }

        return CreateResponseRecord(answers);
    }

    private SurveyResponseRecord CreateScoreResponseRecord()
    {
        List<QuestionnaireScoreSlider> orderedSliders =
            new List<QuestionnaireScoreSlider>(scoreSliders);
        orderedSliders.Sort(
            (left, right) => left.questionIndex.CompareTo(right.questionIndex)
        );
        SurveyAnswerRecord[] answers =
            new SurveyAnswerRecord[orderedSliders.Count];

        for (int i = 0; i < orderedSliders.Count; i++)
        {
            QuestionnaireScoreSlider scoreSlider = orderedSliders[i];
            scoreSlider.Prepare();
            int score = scoreSlider.CurrentScore;
            answers[i] = new SurveyAnswerRecord
            {
                questionIndex = scoreSlider.questionIndex,
                questionId = scoreSlider.questionId,
                questionText = scoreSlider.QuestionTextValue,
                optionIndex = score,
                optionId = "score_" + score,
                optionText = score.ToString()
            };
        }

        return CreateResponseRecord(answers);
    }

    private SurveyResponseRecord CreateResponseRecord(
        SurveyAnswerRecord[] answers)
    {
        bool isOnlinePostMatchSurvey = string.Equals(
            surveyId,
            OnlinePostMatchSurveyId,
            StringComparison.Ordinal
        );
        return new SurveyResponseRecord
        {
            eventType = "survey-response",
            surveyId = IsBlank(surveyId) ? "post_play_survey" : surveyId,
            surveyTitle = IsBlank(surveyTitle) ? "Questionnaire" : surveyTitle,
            sessionId = GetOrCreateSessionId(),
            creativeIdeaId = GetCreativeIdeaId(),
            responseId = Guid.NewGuid().ToString("N"),
            playerName = PlayerNameValue,
            sceneName = SceneManager.GetActiveScene().name,
            officialRound = LevelStudyRecorder.IsOfficialRoundFlow,
            matchId = isOnlinePostMatchSurvey
                ? OnlineMatchContext.PendingSurveyMatchId
                : "",
            roomCode = isOnlinePostMatchSurvey
                ? OnlineMatchContext.PendingSurveyRoomCode
                : "",
            playerNumber = isOnlinePostMatchSurvey
                ? OnlineMatchContext.PendingSurveyPlayerNumber
                : 0,
            timestamp = DateTime.UtcNow.ToString("o"),
            durationSeconds = Mathf.Round((Time.realtimeSinceStartup - startedAt) * 100f) / 100f,
            answers = answers
        };
    }

    private string GetBackendUrl(string path)
    {
        string baseUrl = PublicEndpointResolver.ResolveBackendBaseUrl(
            backendBaseUrl
        );

        return baseUrl + path;
    }

    private string GetOrCreateSessionId()
    {
        return CreativeWorkshopContext.GetOrCreateStudySessionId();
    }

    private void BeginSurveyPair()
    {
        CreativeWorkshopContext.BeginStudySession();
        PlayerPrefs.DeleteKey(PlayerNamePrefsKey);
        PlayerPrefs.Save();
    }

    private void SavePlayerName()
    {
        if (playerNameInput == null || IsBlank(playerNameInput.text))
        {
            return;
        }

        PlayerPrefs.SetString(PlayerNamePrefsKey, playerNameInput.text.Trim());
        PlayerPrefs.Save();
    }

    private string GetCreativeIdeaId()
    {
        return !string.IsNullOrEmpty(CreativeWorkshopContext.IdeaId)
            ? CreativeWorkshopContext.IdeaId
            : PlayerPrefs.GetString(CreativeWorkshopContext.IdeaIdPrefsKey, "");
    }

    private string PlayerNameValue
    {
        get
        {
            if (playerNameInput != null && !IsBlank(playerNameInput.text))
            {
                return playerNameInput.text.Trim();
            }

            return PlayerPrefs.GetString(PlayerNamePrefsKey, "").Trim();
        }
    }

    private static bool IsBlank(string value)
    {
        return string.IsNullOrEmpty(value) || value.Trim().Length == 0;
    }

    private bool UsesExternalSurvey
    {
        get { return !IsBlank(externalSurveyUrl); }
    }

    internal static string BuildExternalSurveyLaunchUrl(
        string externalSurveyUrl,
        string backendBaseUrl,
        string surveyId,
        string studySessionId,
        string matchId = "",
        string roomCode = "",
        int playerNumber = 0)
    {
        if (!TryResolveExternalSurveyBaseUri(externalSurveyUrl, backendBaseUrl, out Uri uri))
        {
            return string.Empty;
        }

        UriBuilder builder = new UriBuilder(uri);

        if (!string.IsNullOrEmpty(builder.Fragment)
            && IsBlank(builder.Fragment.TrimStart('#')))
        {
            builder.Fragment = string.Empty;
        }

        StringBuilder queryBuilder = new StringBuilder();
        string existingQuery = builder.Query.TrimStart('?');

        if (!IsBlank(existingQuery))
        {
            queryBuilder.Append(existingQuery.TrimEnd('&'));
        }

        AppendQueryParameter(queryBuilder, "source", "unity");
        AppendQueryParameter(queryBuilder, "studySessionId", studySessionId);

        if (string.Equals(surveyId, OnlinePostMatchSurveyId, StringComparison.Ordinal))
        {
            AppendQueryParameter(queryBuilder, "matchId", matchId);
            AppendQueryParameter(queryBuilder, "roomCode", roomCode);

            if (playerNumber == 1 || playerNumber == 2)
            {
                AppendQueryParameter(
                    queryBuilder,
                    "playerNumber",
                    playerNumber == 1 ? "1" : "2"
                );
            }
        }

        builder.Query = queryBuilder.ToString();
        return builder.Uri.AbsoluteUri;
    }

    private static bool TryResolveExternalSurveyBaseUri(
        string externalSurveyUrl,
        string backendBaseUrl,
        out Uri uri)
    {
        uri = null;
        string candidate = externalSurveyUrl == null ? "" : externalSurveyUrl.Trim();

        if (IsBlank(candidate))
        {
            return false;
        }

        if (candidate.StartsWith("/", StringComparison.Ordinal))
        {
            if (candidate.StartsWith("//", StringComparison.Ordinal)
                || candidate.StartsWith("/\\", StringComparison.Ordinal))
            {
                return false;
            }

            string resolvedBaseUrl = PublicEndpointResolver.ResolveBackendBaseUrl(
                backendBaseUrl
            );

            if (!PublicEndpointResolver.TryGetSafeHttpUri(resolvedBaseUrl, out Uri baseUri))
            {
                return false;
            }

            string combined = resolvedBaseUrl.TrimEnd('/') + candidate;

            if (!PublicEndpointResolver.TryGetSafeHttpUri(combined, out Uri combinedUri))
            {
                return false;
            }

            if (!string.Equals(
                    combinedUri.GetLeftPart(UriPartial.Authority),
                    baseUri.GetLeftPart(UriPartial.Authority),
                    StringComparison.OrdinalIgnoreCase))
            {
                return false;
            }

            uri = combinedUri;
            return true;
        }

        return PublicEndpointResolver.TryGetSafeHttpUri(candidate, out uri);
    }

    private static void AppendQueryParameter(
        StringBuilder queryBuilder,
        string key,
        string value)
    {
        if (string.IsNullOrEmpty(key) || IsBlank(value))
        {
            return;
        }

        if (queryBuilder.Length > 0)
        {
            queryBuilder.Append('&');
        }

        queryBuilder.Append(Uri.EscapeDataString(key));
        queryBuilder.Append('=');
        queryBuilder.Append(Uri.EscapeDataString(value.Trim()));
    }
}

[Serializable]
public class SurveyResponseRecord
{
    public string eventType;
    public string surveyId;
    public string surveyTitle;
    public string sessionId;
    public string creativeIdeaId;
    public string responseId;
    public string playerName;
    public string sceneName;
    public bool officialRound;
    public string matchId;
    public string roomCode;
    public int playerNumber;
    public string timestamp;
    public float durationSeconds;
    public SurveyAnswerRecord[] answers;
}

[Serializable]
public class SurveyAnswerRecord
{
    public int questionIndex;
    public string questionId;
    public string questionText;
    public int optionIndex;
    public string optionId;
    public string optionText;
}

[Serializable]
public class SurveySubmissionStatusResponse
{
    public bool submitted;
    public string surveyId;
    public string checkedBy;
}
