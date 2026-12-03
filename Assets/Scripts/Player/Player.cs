using UnityEngine;

public class Player : GridPlayerController
{
    protected override Vector3 ReadMoveDirection()
    {
        return ReadStandardMoveDirection();
    }
}
