using UnityEngine;

public class Box : MonoBehaviour
{
    public Transform start;
    public LevelManager LM;

    [Header("Visual Interpolation")]
    [SerializeField] private Transform visualTransform;
    [SerializeField] private float slideDuration = 0.11f;
    [SerializeField] private float bumpDistance = 0.06f;
    [SerializeField] private float bumpDuration = 0.10f;
    [SerializeField] private float targetPulseScale = 0.10f;
    [SerializeField] private float targetPulseDuration = 0.18f;

    private bool isReached;
    private bool initializedVisual;
    private Vector3 baseLocalPosition;
    private Vector3 baseLocalScale = Vector3.one;

    private Vector3 glideStartWorldOffset;
    private float glideElapsed;
    private bool isGliding;

    private Vector3 bumpWorldDirection;
    private float bumpElapsed;
    private bool isBumping;

    private float targetPulseElapsed;
    private bool isTargetPulsing;

    public void Move(Vector3 dir)
    {
        EnsureVisualInitialized();
        Vector3 prevVisualWorld = visualTransform != null ? visualTransform.position : transform.position;

        transform.position += dir;
        Physics2D.SyncTransforms();

        if (visualTransform != null)
        {
            Vector3 restWorld = transform.TransformPoint(baseLocalPosition);
            glideStartWorldOffset = prevVisualWorld - restWorld;
            glideElapsed = 0f;
            isGliding = true;
            isBumping = false;
            bumpElapsed = 0f;
            ApplyVisualTransform();
        }
    }

    public void PlayBlockedBump(Vector3 dir)
    {
        EnsureVisualInitialized();
        if (visualTransform == null)
        {
            return;
        }

        bumpWorldDirection = dir.sqrMagnitude > 0.0001f ? dir.normalized : Vector3.right;
        bumpElapsed = 0f;
        isBumping = true;
        ApplyVisualTransform();
    }

    public void ResetVisualState()
    {
        EnsureVisualInitialized();
        isGliding = false;
        isBumping = false;
        isTargetPulsing = false;
        glideElapsed = 0f;
        bumpElapsed = 0f;
        targetPulseElapsed = 0f;
        glideStartWorldOffset = Vector3.zero;

        if (visualTransform != null)
        {
            visualTransform.localPosition = baseLocalPosition;
            visualTransform.localScale = baseLocalScale;
        }
    }

    public void Awake()
    {
        if (start != null)
        {
            transform.position = start.position;
        }

        ResetVisualState();
    }

    private void Update()
    {
        Reach();

        if (!isGliding && !isBumping && !isTargetPulsing)
        {
            return;
        }

        if (isGliding)
        {
            glideElapsed += Time.deltaTime;
            if (glideElapsed >= slideDuration)
            {
                glideElapsed = slideDuration;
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

        if (isTargetPulsing)
        {
            targetPulseElapsed += Time.deltaTime;
            if (targetPulseElapsed >= targetPulseDuration)
            {
                targetPulseElapsed = targetPulseDuration;
                isTargetPulsing = false;
            }
        }

        ApplyVisualTransform();
    }

    public void Reach()
    {
        if (isOnTarget() && !isReached)
        {
            isReached = true;
            TriggerTargetPulse();
            if (LM != null)
            {
                LM.BoxReachTarget();
            }
        }
        else if (!isOnTarget() && isReached)
        {
            isReached = false;
            if (LM != null)
            {
                LM.BoxLeaveTarget();
            }
        }
    }

    public bool isOnTarget()
    {
        Collider2D[] hit = Physics2D.OverlapCircleAll(transform.position, 0.1f);

        foreach (Collider2D collider in hit)
        {
            if (collider.CompareTag("Target"))
            {
                return true;
            }
        }

        return false;
    }

    private void EnsureVisualInitialized()
    {
        if (initializedVisual)
        {
            return;
        }

        initializedVisual = true;
        if (visualTransform == null)
        {
            visualTransform = transform.Find("Visual");
        }

        if (visualTransform != null)
        {
            baseLocalPosition = visualTransform.localPosition;
            baseLocalScale = visualTransform.localScale;
        }
    }

    private void TriggerTargetPulse()
    {
        EnsureVisualInitialized();
        if (visualTransform == null)
        {
            return;
        }

        targetPulseElapsed = 0f;
        isTargetPulsing = true;
        ApplyVisualTransform();
    }

    private void ApplyVisualTransform()
    {
        if (visualTransform == null)
        {
            return;
        }

        Vector3 worldOffset = Vector3.zero;
        if (isGliding)
        {
            float t = slideDuration > 0f ? Mathf.Clamp01(glideElapsed / slideDuration) : 1f;
            float inv = 1f - t;
            float eased = 1f - (inv * inv * inv);
            worldOffset += Vector3.LerpUnclamped(glideStartWorldOffset, Vector3.zero, eased);
        }

        if (isBumping)
        {
            float bt = bumpDuration > 0f ? Mathf.Clamp01(bumpElapsed / bumpDuration) : 1f;
            worldOffset += bumpWorldDirection * (Mathf.Sin(bt * Mathf.PI) * bumpDistance);
        }

        visualTransform.localPosition = baseLocalPosition + transform.InverseTransformVector(worldOffset);

        float pulse = 0f;
        if (isTargetPulsing)
        {
            float pt = targetPulseDuration > 0f ? Mathf.Clamp01(targetPulseElapsed / targetPulseDuration) : 1f;
            pulse = Mathf.Sin(pt * Mathf.PI) * targetPulseScale;
        }

        visualTransform.localScale = baseLocalScale * (1f + pulse);
    }
}
