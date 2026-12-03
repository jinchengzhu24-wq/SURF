using UnityEngine;

public class Player2 : GridPlayerController
{
    protected override Vector3 ReadMoveDirection()
    {
        return ReadStandardMoveDirection();
    }
}
