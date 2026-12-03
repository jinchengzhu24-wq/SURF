using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Tilemaps;

public abstract class GridPlayerController : MonoBehaviour
{
    public float moveDistance = 1f;
    public bool inputEnabled = true;

    private readonly List<Tilemap> blockingTilemaps = new List<Tilemap>();

    private void Awake()
    {
        RefreshBlockingTilemaps();
    }

    private void Update()
    {
        if (!inputEnabled)
        {
            return;
        }

        Move();
    }

    public void SetInputEnabled(bool enabled)
    {
        inputEnabled = enabled;
    }

    protected abstract Vector3 ReadMoveDirection();

    protected static Vector3 ReadStandardMoveDirection()
    {
        Vector3 dir = Vector3.zero;

        if (Input.GetKeyDown(KeyCode.W) || Input.GetKeyDown(KeyCode.UpArrow))
        {
            dir = Vector3.up;
        }

        if (Input.GetKeyDown(KeyCode.S) || Input.GetKeyDown(KeyCode.DownArrow))
        {
            dir = Vector3.down;
        }

        if (Input.GetKeyDown(KeyCode.A) || Input.GetKeyDown(KeyCode.LeftArrow))
        {
            dir = Vector3.left;
        }

        if (Input.GetKeyDown(KeyCode.D) || Input.GetKeyDown(KeyCode.RightArrow))
        {
            dir = Vector3.right;
        }

        return dir;
    }

    private void Move()
    {
        Vector3 dir = ReadMoveDirection();

        if (dir == Vector3.zero)
        {
            return;
        }

        FaceHorizontalDirection(dir.x);

        Vector3 nextPos = transform.position + dir * moveDistance;

        if (IsBlocked(nextPos))
        {
            return;
        }

        Box box = GetBox(nextPos);
        bool pushedBox = false;

        if (box != null)
        {
            Vector3 boxNextPos = box.transform.position + dir * moveDistance;

            if (IsBlocked(boxNextPos) || GetBox(boxNextPos) != null)
            {
                return;
            }

            box.Move(dir * moveDistance);
            pushedBox = true;
        }

        transform.position = nextPos;
        Physics2D.SyncTransforms();
        LevelStudyRecorder.RecordPlayerMove(pushedBox);
        if (box != null)
        {
            box.Reach();
        }
    }

    private void FaceHorizontalDirection(float horizontalDirection)
    {
        if (Mathf.Approximately(horizontalDirection, 0f))
        {
            return;
        }

        Vector3 scale = transform.localScale;
        float horizontalScale = Mathf.Abs(scale.x);

        if (Mathf.Approximately(horizontalScale, 0f))
        {
            return;
        }

        scale.x = horizontalDirection < 0f ? -horizontalScale : horizontalScale;
        transform.localScale = scale;
    }

    private bool IsBlocked(Vector3 position)
    {
        if (IsBlockedByTilemap(position))
        {
            return true;
        }

        Collider2D[] hits = Physics2D.OverlapPointAll(position);

        for (int i = 0; i < hits.Length; i++)
        {
            if (hits[i].CompareTag("Wall") || hits[i].CompareTag("Water"))
            {
                return true;
            }
        }

        return false;
    }

    private bool IsBlockedByTilemap(Vector3 position)
    {
        if (blockingTilemaps.Count == 0)
        {
            RefreshBlockingTilemaps();
        }

        for (int i = 0; i < blockingTilemaps.Count; i++)
        {
            Tilemap tilemap = blockingTilemaps[i];

            if (tilemap == null)
            {
                continue;
            }

            Vector3Int cell = tilemap.WorldToCell(position);
            if (tilemap.HasTile(cell))
            {
                return true;
            }
        }

        return false;
    }

    private void RefreshBlockingTilemaps()
    {
        blockingTilemaps.Clear();

        Tilemap[] tilemaps = FindObjectsOfType<Tilemap>();

        for (int i = 0; i < tilemaps.Length; i++)
        {
            Tilemap tilemap = tilemaps[i];

            if (tilemap.CompareTag("Wall") || tilemap.CompareTag("Water"))
            {
                blockingTilemaps.Add(tilemap);
            }
        }
    }

    private Box GetBox(Vector3 position)
    {
        Collider2D[] hits = Physics2D.OverlapPointAll(position);

        for (int i = 0; i < hits.Length; i++)
        {
            Box box = hits[i].GetComponent<Box>();
            if (box != null)
            {
                return box;
            }
        }

        return null;
    }
}
