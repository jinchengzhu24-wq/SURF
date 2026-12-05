using UnityEngine;

public class PlayerAnimation : MonoBehaviour
{
    private static readonly int IsMovingHash = Animator.StringToHash("IsMoving");
    private static readonly int HopHash = Animator.StringToHash("Hop");
    private static readonly int PushHash = Animator.StringToHash("Push");
    private static readonly int WinHash = Animator.StringToHash("Win");

    [Header("Visual Interpolation")]
    [SerializeField] private Transform visualTransform;
    [SerializeField] private float stepDuration = 0.11f;
    [SerializeField] private float pushDuration = 0.12f;
    [SerializeField] private float stepArcHeight = 0.08f;
    [SerializeField] private float pushArcHeight = 0.04f;
    [SerializeField] private float moveHoldDuration = 0.15f;
    [SerializeField] private float bumpDistance = 0.14f;
    [SerializeField] private float bumpDuration = 0.10f;
    [SerializeField] private float pushSquashAmount = 0.10f;

    private Animator animator;
    private bool initialized;
    private bool hasIsMovingParam;
    private bool hasHopParam;
    private bool hasPushParam;
    private bool hasWinParam;
    private bool winParamIsBool;

    private Vector3 baseLocalPosition;
    private Vector3 baseLocalScale = Vector3.one;

    private Vector3 glideStartWorldOffset;
    private float glideDuration;
    private float glideArcHeight;
    private float glideElapsed;
    private bool isGliding;

    private Vector3 pushSquashDir;
    private float pushSquashStrength;

    private Vector3 bumpWorldDirection;
    private float bumpElapsed;
    private bool isBumping;

    private float moveHoldRemaining;
    private bool hasWon;

    private void Awake()
    {
        EnsureInitialized();
    }

    private void Start()
    {
        EnsureInitialized();
    }

    private void Update()
    {
        if (moveHoldRemaining > 0f)
        {
            moveHoldRemaining -= Time.deltaTime;
            if (moveHoldRemaining <= 0f)
            {
                moveHoldRemaining = 0f;
                if (!hasWon && animator != null && hasIsMovingParam)
                {
                    animator.SetBool(IsMovingHash, false);
                }
            }
        }

        if (!isGliding && !isBumping)
        {
            return;
        }

        if (isGliding)
        {
            glideElapsed += Time.deltaTime;
            if (glideElapsed >= glideDuration)
            {
                glideElapsed = glideDuration;
                isGliding = false;
            }
        }

        if (isBumping)
        {
            bumpElapsed += Time.deltaTime;
            if (bumpElapsed >= bumpDuration)
            {
                bumpElapsed = bumpDuration;
                isBumping = false;
            }
        }

        ApplyVisualTransform();

        if (!isGliding)
        {
            pushSquashStrength = 0f;
        }
    }

    public Vector3 GetCurrentVisualWorldPosition()
    {
        EnsureInitialized();
        return visualTransform != null ? visualTransform.position : transform.position;
    }

    public void PlayStep(Vector3 previousVisualWorldPosition, Vector3 moveDirection, bool pushedBox)
    {
        EnsureInitialized();

        if (visualTransform != null)
        {
            Vector3 restWorld = transform.TransformPoint(baseLocalPosition);
            glideStartWorldOffset = previousVisualWorldPosition - restWorld;
            glideDuration = pushedBox ? Mathf.Max(0.01f, pushDuration) : Mathf.Max(0.01f, stepDuration);
            glideArcHeight = pushedBox ? pushArcHeight : stepArcHeight;
            glideElapsed = 0f;
            isGliding = true;

            pushSquashDir = moveDirection.sqrMagnitude > 0.0001f ? moveDirection.normalized : Vector3.right;
            pushSquashStrength = pushedBox ? pushSquashAmount : 0f;

            isBumping = false;
            bumpElapsed = 0f;
        }

        if (!hasWon && animator != null)
        {
            if (pushedBox)
            {
                if (hasIsMovingParam)
                {
                    animator.SetBool(IsMovingHash, false);
                    moveHoldRemaining = 0f;
                }

                if (hasHopParam)
                {
                    animator.ResetTrigger(HopHash);
                }

                if (hasPushParam)
                {
                    animator.ResetTrigger(PushHash);
                    animator.SetTrigger(PushHash);
                }
            }
            else
            {
                if (hasHopParam)
                {
                    if (hasPushParam)
                    {
                        animator.ResetTrigger(PushHash);
                    }

                    animator.ResetTrigger(HopHash);
                    animator.SetTrigger(HopHash);
                }

                if (hasIsMovingParam)
                {
                    animator.SetBool(IsMovingHash, true);
                    moveHoldRemaining = moveHoldDuration;
                }
            }
        }

        ApplyVisualTransform();
    }

    public void PlayBump(Vector3 blockedDirection)
    {
        EnsureInitialized();

        if (visualTransform == null)
        {
            return;
        }

        bumpWorldDirection = blockedDirection.sqrMagnitude > 0.0001f ? blockedDirection.normalized : Vector3.right;
        bumpElapsed = 0f;
        isBumping = true;
        ApplyVisualTransform();
    }

    public void ResetVisualState()
    {
        EnsureInitialized();

        isGliding = false;
        isBumping = false;
        glideElapsed = 0f;
        bumpElapsed = 0f;
        glideStartWorldOffset = Vector3.zero;
        glideArcHeight = 0f;
        pushSquashStrength = 0f;
        moveHoldRemaining = 0f;

        if (visualTransform != null)
        {
            visualTransform.localPosition = baseLocalPosition;
            visualTransform.localScale = baseLocalScale;
        }
    }

    public void Win()
    {
        EnsureInitialized();
        hasWon = true;
        moveHoldRemaining = 0f;

        if (animator == null)
        {
            return;
        }

        if (hasIsMovingParam)
        {
            animator.SetBool(IsMovingHash, false);
        }

        if (hasHopParam)
        {
            animator.ResetTrigger(HopHash);
        }

        if (hasPushParam)
        {
            animator.ResetTrigger(PushHash);
        }

        if (hasWinParam)
        {
            if (winParamIsBool)
            {
                animator.SetBool(WinHash, true);
            }
            else
            {
                animator.SetTrigger(WinHash);
            }
        }
        else
        {
            animator.SetTrigger("Win");
        }
    }

    private void EnsureInitialized()
    {
        if (initialized)
        {
            return;
        }

        initialized = true;
        animator = GetComponentInChildren<Animator>();

        if (visualTransform == null)
        {
            visualTransform = animator != null ? animator.transform : transform.Find("Visual");
        }

        if (visualTransform != null)
        {
            baseLocalPosition = visualTransform.localPosition;
            baseLocalScale = visualTransform.localScale;
        }

        CacheAnimatorParameters();
    }

    private void CacheAnimatorParameters()
    {
        hasIsMovingParam = false;
        hasHopParam = false;
        hasPushParam = false;
        hasWinParam = false;
        winParamIsBool = false;

        if (animator == null)
        {
            return;
        }

        AnimatorControllerParameter[] parameters = animator.parameters;
        for (int i = 0; i < parameters.Length; i++)
        {
            AnimatorControllerParameter param = parameters[i];
            if (param.nameHash == IsMovingHash)
            {
                hasIsMovingParam = true;
            }
            else if (param.nameHash == HopHash)
            {
                hasHopParam = true;
            }
            else if (param.nameHash == PushHash)
            {
                hasPushParam = true;
            }
            else if (param.nameHash == WinHash)
            {
                hasWinParam = true;
                winParamIsBool = param.type == AnimatorControllerParameterType.Bool;
            }
        }
    }

    private void ApplyVisualTransform()
    {
        if (visualTransform == null)
        {
            return;
        }

        Vector3 worldOffset = Vector3.zero;
        float pushPulse = 0f;

        if (isGliding)
        {
            float t = glideDuration > 0f ? Mathf.Clamp01(glideElapsed / glideDuration) : 1f;
            float inv = 1f - t;
            float eased = 1f - (inv * inv * inv);

            Vector3 glideWorldOffset = Vector3.LerpUnclamped(glideStartWorldOffset, Vector3.zero, eased);
            Vector3 arcWorldOffset = Vector3.up * (Mathf.Sin(t * Mathf.PI) * glideArcHeight);
            worldOffset += glideWorldOffset + arcWorldOffset;

            if (pushSquashStrength > 0f)
            {
                pushPulse = Mathf.Sin(t * Mathf.PI) * pushSquashStrength;
            }
        }

        if (isBumping)
        {
            float bt = bumpDuration > 0f ? Mathf.Clamp01(bumpElapsed / bumpDuration) : 1f;
            worldOffset += bumpWorldDirection * (Mathf.Sin(bt * Mathf.PI) * bumpDistance);
        }

        visualTransform.localPosition = baseLocalPosition + transform.InverseTransformVector(worldOffset);

        if (pushPulse > 0f)
        {
            if (Mathf.Abs(pushSquashDir.x) >= Mathf.Abs(pushSquashDir.y))
            {
                visualTransform.localScale = new Vector3(
                    baseLocalScale.x * (1f + pushPulse),
                    baseLocalScale.y * (1f - pushPulse * 0.8f),
                    baseLocalScale.z
                );
            }
            else
            {
                visualTransform.localScale = new Vector3(
                    baseLocalScale.x * (1f - pushPulse * 0.8f),
                    baseLocalScale.y * (1f + pushPulse),
                    baseLocalScale.z
                );
            }
        }
        else
        {
            visualTransform.localScale = baseLocalScale;
        }
    }
}