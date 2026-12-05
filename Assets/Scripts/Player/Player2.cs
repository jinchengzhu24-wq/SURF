using UnityEngine;

public class Player2 : GridPlayerController
{
    protected override bool SpriteFacesRightByDefault => false;

    protected override Vector3 ReadMoveDirection()
    {
        return ReadStandardMoveDirection();
    }
}
